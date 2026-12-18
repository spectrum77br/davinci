'use strict';
// ─── Pedidos › Pedidos: coluna "Devolução" e a janela "Devolução do pedido N" (M-836, parte D de 8, 13/12/2026) ──
// Prévia "Devolução vai para Pedidos", aprovada pelo dono em 13/12/2026. A coluna Devolução (grupo Devolução, depois do
// Vídeo devolução; ligada por padrão; só da tela) mostra, no pedido em Aguardando Devolução (83957), o botão amarelo
// "Iniciar" para quem pode mudar a situação (o servidor diz: `pode_iniciar` na leitura da expedição, a mesma
// troca.pode_escrever do POST da situação); com a devolução já salva, a data; nas outras, "—". Quem só consulta (o
// Pedidos dos grupos) vê a data ou "—", sem botão.
// A janela, no molde do Finalizar manutenção (pedidos2-manutencao.js): × no canto, o subtítulo (conta · cliente ·
// compra · descrição · total), em cima Responsável* | O pacote chegou?* | Vídeo da devolução (opcional desde 17/12/2026,
// Eduardo: "tire a obrigatoriedade do video devolução"; com link, só vale link http);
// com Sim, uma linha por PEÇA (o kit aberto, por unidade, código sem tag): Peça | Código | Custo | O que fazer* |
// Detalhe; com Não, "O que aconteceu?*" para o pedido todo. Embaixo, o quadro "Ao salvar", ao vivo (só prévia: quem
// decide é o servidor). Salvar só liga sem nada faltando ("Falta: …") e manda UM envio para a rota da parte B
// (POST /api/pedidos-venda/{numero}/devolucao, Idempotency-Key: a mesma no reenvio do MESMO envio): a tela não decide
// estoque, código, z, chamado nem situação. Deu certo: fecha; a Situação e a Devolução da linha mudam sem reler.
// O produto que veio no lugar (Perdimento): o formulário do Novo produto (product-list.js, p2NovoHtml/p2NovoFalta/
// p2NovoCorpo/p2NovoLer) SEM o Salvar dele: "Salvar e dar entrada" só GUARDA na janela; quem grava é o Salvar da
// devolução. O código "sai na sequência" (o servidor escolhe; nasce sem tag) e o armazém vai à parte.
// M-837 (parte E): o painel "Situações do pedido N" abre esta janela no modo `peca` (só as peças escolhidas, o "O que
// fazer" já escolhido), que manda os dados no POST /api/pedidos-venda/{numero}/situacao (`peca`/`pecas`).
// Contrato da parte B (contrato_devolucao_1412.md v3): a peça é a `chave` (código vendido + nº da unidade; gravada, também
// o `id`), o serviço vai pelo NOME, o armazém pelo código (".pi"), o vídeo gravado vem como texto.
const PDV_AGUARDANDO=83957,PDV_ENTREGUE=83953,PDV_MANUTENCAO=84677,PDV_PERDIMENTO=83956,PDV_PROBLEMAS=83960,PDV_RESOLVIDO=545902;
const PDV_NOMES={[PDV_ENTREGUE]:'Entregue',[PDV_MANUTENCAO]:'Manutenção',[PDV_PERDIMENTO]:'Perdimento',[PDV_PROBLEMAS]:'Problemas',[PDV_RESOLVIDO]:'Resolvido',[PDV_AGUARDANDO]:'Aguardando Devolução'};
// A pior das peças manda no pedido: Problemas › Perdimento › Manutenção › Aguardando › Resolvido.
const PDV_PIOR=[PDV_PROBLEMAS,PDV_PERDIMENTO,PDV_MANUTENCAO,PDV_AGUARDANDO,PDV_RESOLVIDO];
// As 5 saídas da devolução (as do Cadastros › Pedidos › Transições a partir de Aguardando Devolução).
const PDV_SAIDAS=new Set([PDV_ENTREGUE,PDV_MANUTENCAO,PDV_PERDIMENTO,PDV_PROBLEMAS,PDV_RESOLVIDO]);
const PDV_OQUE=[PDV_MANUTENCAO,PDV_PERDIMENTO,PDV_RESOLVIDO];
// Chegou = Não, na ordem das Transições; Manutenção e Resolvido travados.
const PDV_NAO=[[PDV_ENTREGUE,'cliente desistiu; nada no estoque, sem chamado'],[PDV_MANUTENCAO,''],[PDV_PERDIMENTO,'cliente ficou com o produto'],[PDV_PROBLEMAS,'extraviado'],[PDV_RESOLVIDO,'']];
const PDV_TRAVADO_NAO='só quando o pacote chegou';
const PDV_SERV_VAZIO='Cadastre os serviços em Cadastros › Pedidos › Serviços';
const PDV_REEMBOLSO='Quando reembolsar, a linha entra sozinha em Pedidos › Reembolsos.';
const PDV_DICA_INICIAR='Iniciar a devolução: o que chegou e o que fazer com cada peça';
const PDV_SEM_PODER='Aguardando a devolução. Quem pode mudar a situação do pedido inicia por aqui.';
const PDV_ERRO_LER='Não foi possível ler o pedido agora.';
const PDV_MSG=(n,nome)=>`Devolução do pedido ${n} salva. Situação: ${nome}.`;
const pdvNome=id=>PDV_NOMES[Number(id)]||String(id??'');
function pdvPior(ids){
 let melhor=-1;for(const id of ids){const i=PDV_PIOR.indexOf(Number(id));if(i>=0&&(melhor<0||i<melhor))melhor=i;}
 return melhor>=0?PDV_PIOR[melhor]:(ids.length?Number(ids[0]):null);
}
// "Alex Douglas Oliveira Pinto" → "Alex P."
function pdvCliente(nome){const p=String(nome||'').trim().split(/\s+/).filter(Boolean);return p.length>1?`${p[0]} ${p[p.length-1][0].toUpperCase()}.`:(p[0]||'');}
const pdvTag=a=>String(a?.armazem??'').replace(/^\./,'').toLowerCase();
// Celular nunca vai para .cd nem .dv (a lista vem do servidor; aqui é a 2ª trava, nunca o contrário).
function pdvArmazensDe(lista,celular){
 const a=(Array.isArray(lista)?lista:[]).filter(x=>x&&typeof x.armazem==='string');
 return celular?a.filter(x=>!['cd','dv'].includes(pdvTag(x))):a;
}
const pdvArmNome=a=>String(a.nome||pdvTag(a)||a.armazem);
const pdvArmTexto=a=>{const n=Number(a.disponivel);return Number.isFinite(n)?`${pdvArmNome(a)} · ${qty(n)} ${n===1?'disponível':'disponíveis'}`:pdvArmNome(a);};
const pdvValor=t=>{const n=typeof p2NovoNumero==='function'?p2NovoNumero(t):Number(String(t||'').replace(',','.'));return Number.isFinite(n)?Math.round(n*100)/100:NaN;};
const pdvServOk=(t,max)=>{const n=pdvValor(t);return n>0&&n<=Number(max);};
const pdvDinheiro=v=>Number.isFinite(Number(v))&&v!==null&&v!==''?brl(v):pvDash;
// O vídeo já gravado (texto; aceita também {link}).
const pdvVideoGravado=p=>{const v=typeof p?.video==='string'?p.video:p?.video?.link;return pvLinkOk(v)?v:'';};
// Quem é a peça no envio: o id (gravada) ou a chave da parte B; o código só por último.
const pdvPecaRef=pc=>String(pc?.id??pc?.chave??pc?.codigo??'');
const pdvPecaEh=(pc,refs)=>[pc?.id,pc?.chave].some(v=>v!==undefined&&v!==null&&refs.includes(String(v)));
// O pacote chegou, para esta peça: na devolução, o do topo; numa peça já gravada, Manutenção e Resolvido = sim, Problemas =
// não, Perdimento = como estava (a regra da parte B).
function pdvChegou(c,x){
 if(c.modo==='devolucao')return c.chegou;
 if(x.oque===PDV_MANUTENCAO||x.oque===PDV_RESOLVIDO)return true;
 if(x.oque===PDV_PROBLEMAS)return false;
 return x.info.chegou===true;
}
const pdvPedeFabrica=(c,x)=>x.oque===PDV_MANUTENCAO||x.oque===PDV_PERDIMENTO&&pdvChegou(c,x)===true;
const pdvPodeOutro=(c,x)=>x.oque===PDV_PERDIMENTO&&pdvChegou(c,x)===true;
// "2026-12-03T10:00:00+00:00" → "03/12/2026" (o dia em Brasília, como a lista).
const pdvData=v=>{const q=v?pvQuando(v):null;return q?`${q.dia}/${q.ano}`:String(v||'');};

// ─── A coluna ────────────────────────────────────────────────────────────────────────────────────
function pvDevolucaoCell(s){
 if(!s?.bling_number||pvPresencial(s))return `<td>${pvDash}</td>`;
 if(pvExp.state==='erro')return pvExpVazio();
 const x=pvExpOf(s);
 if(String(s.bling_situation??'')===String(PDV_AGUARDANDO)){
  // 17/12/2026 ("o grupo dela no caso"): quem tem Devoluções "editar" no grupo também inicia (o servidor diz em podeIniciar).
  if(pvExp.podeIniciar===true)return `<td class="pv-devolucao"><button type="button" class="pv-devolucao-iniciar" data-pv-devolucao="${esc(pvSaleKey(s))}" title="${esc(PDV_DICA_INICIAR)}">Iniciar</button></td>`;
  return `<td${pvTip(PDV_SEM_PODER)} data-pv-devolucao-sem>${pvDash}</td>`;
 }
 const em=x?.devolucao_em,q=em?pvQuando(em):null;
 return q?`<td title="${esc(`Devolução salva em ${pvDiaAnoHora(em)}`)}" data-pv-devolucao-em>${esc(`${q.dia}/${q.ano}`)}</td>`:`<td>${pvDash}</td>`;
}
document.addEventListener('click',e=>{
 const b=e.target.closest?.('[data-pv-devolucao]');if(!b||!pvOnList()||pvExp.podeIniciar!==true)return;
 e.preventDefault();const v=pvSaleOf(b.dataset.pvDevolucao);if(v)pdvAbrir(v,{origem:b});
});

// ─── A janela ────────────────────────────────────────────────────────────────────────────────────
// c.modo: 'devolucao' (Iniciar: a rota Salvar da parte B, só com o pedido em Aguardando Devolução) ou 'peca' (do painel
// Situações, parte E: as peças escolhidas, com o "O que fazer" fixo, pelo POST da situação).
let pdv=null;
function pdvAbrir(venda,opts={}){
 if(pdv?.busy)return null;
 const numero=pvNumeroDe(venda);if(!numero)return null;
 // M-1049 (Prévia 185): o aria-label com o nome da plataforma + o nº dela ("Devolução do pedido Mercado Livre 2000…");
 // o título à vista com o símbolo + o nº. Sem nº da plataforma, o nº que o pedido já tem. A chave (numero) não muda.
 const titulo=`Devolução do pedido ${pvPedidoTexto(venda)||numero}`;
 const d=openProductDialog('pdv-janela',esc(titulo),`<button type="button" class="pm-fin-x" data-pdv-fechar aria-label="Fechar" title="Fechar">×</button><p class="pm-fin-pedido pdv-sub" data-pdv-sub></p><div class="pdv-corpo" data-pdv-corpo></div><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><span class="pdv-falta" data-pdv-falta></span><button type="button" class="secondary" data-pdv-cancelar>Cancelar</button><button type="button" data-pdv-salvar disabled>Salvar</button></div>`);
 d.querySelector('h2').innerHTML=`Devolução do pedido ${pvNumeroVisivel(venda)?pvPedidoHtml(venda):esc(numero)}`;
 d.classList.add('pm-fin-dialog','pdv-dialog');d.tabIndex=-1;
 const c=pdv={numero,venda,dialog:d,modo:opts.modo==='peca'?'peca':'devolucao',so:Array.isArray(opts.pecas)?opts.pecas.map(String):null,
  para:opts.para??null,de:opts.de??null,observacao:opts.observacao||'',preset:opts.preset??null,outras:Array.isArray(opts.outras)?opts.outras:[],
  depois:typeof opts.depois==='function'?opts.depois:null,origem:opts.origem||null,uma:opts.uma===true,
  previa:null,estado:'lendo',resp:'',chegou:null,video:'',aconteceu:null,pecas:[],busy:false,seq:0};
 let fora=false;
 const noFundo=e=>{if(e.target!==d)return false;const r=d.getBoundingClientRect();return !(r.width>0&&e.clientX>=r.left&&e.clientX<=r.right&&e.clientY>=r.top&&e.clientY<=r.bottom);};
 d.addEventListener('mousedown',e=>{fora=noFundo(e);});
 d.addEventListener('click',e=>{
  const t=e.target,era=fora;fora=false;
  if(t.closest('[data-pdv-fechar],[data-pdv-cancelar]')){pdvFechar(c);return;}
  if(t.closest('[data-pdv-salvar]')){pdvSalvar(c);return;}
  if(t.closest('[data-pdv-tentar]')){pdvLer(c);return;}
  const cad=t.closest('[data-pdv-cadastrar]');if(cad){e.preventDefault();pdvProdutoAbrir(c,Number(cad.dataset.pdvCadastrar));return;}
  if(era&&noFundo(e))pdvFechar(c);
 });
 d.addEventListener('change',e=>pdvMudou(c,e.target));
 d.addEventListener('input',e=>pdvDigitou(c,e.target));
 d.addEventListener('keydown',e=>{
  if(e.key==='Escape'){e.preventDefault();e.stopPropagation();pdvFechar(c);return;}
  if(e.key==='Enter'&&e.target.matches?.('input:not([type=checkbox])'))e.preventDefault();
 });
 d.addEventListener('close',()=>{if(pdv===c&&!c.busy)pdv=null;});
 d.focus();
 pdvLer(c);
 return c;
}
async function pdvLer(c){
 const seq=++c.seq;c.previa=null;c.estado='lendo';pdvErro(c,'');pdvDesenhar(c);
 let p=null;
 try{p=await pvDavinciGet(`/api/pedidos-venda/${encodeURIComponent(c.numero)}/devolucao`);}catch(_){p=null;}
 if(seq!==c.seq||!c.dialog.isConnected)return;
 if(!p){c.estado='erro';pdvDesenhar(c);return;}
 c.previa=p;c.estado='ok';
 const eu=p.eu??p.responsavel_atual??'';
 c.resp=(Array.isArray(p.responsaveis)?p.responsaveis:[]).some(u=>String(u.id)===String(eu))?String(eu):'';
 const pecas=(Array.isArray(p.pecas)?p.pecas:[]).filter(pc=>pc&&pc.codigo&&(!c.so||pdvPecaEh(pc,c.so)));
 c.pecas=pecas.map(info=>({info,oque:c.modo==='peca'?Number(c.para):null,fabrica:null,serv:{},armazem:null,outro:false,produto:null}));
 // Do painel (pedido em Aguardando Devolução ainda sem peças): a saída escolhida já vem marcada.
 const pre=Number(c.preset);
 if(c.modo==='devolucao'&&pre){
  if(pre===PDV_ENTREGUE||pre===PDV_PROBLEMAS){c.chegou=false;c.aconteceu=pre;}
  else if(pre===PDV_MANUTENCAO||pre===PDV_RESOLVIDO){c.chegou=true;for(const x of c.pecas)x.oque=pre;}
 }
 pdvDesenhar(c);
}
function pdvErro(c,texto){const box=c.dialog.querySelector('.p2-dialog-error');if(!box)return;box.textContent=texto||'';box.hidden=!texto;}
const pdvPlataforma=c=>String(c.previa?.plataforma||pvMarketplace(c.venda)||'plataforma');
function pdvSub(c){
 const v=c.venda,p=c.previa||{},desc=p.descricao||(v.itens||[]).map(i=>i.nome).filter(Boolean).join(' + '),total=p.total??v.total;
 return [p.conta||v.store,pdvCliente(p.cliente??v.buyer),pdvData(p.compra||v.data),desc,total!==null&&total!==undefined&&total!==''&&Number.isFinite(Number(total))?brl(total):''].filter(Boolean).join(' · ');
}

// ─── O desenho ───────────────────────────────────────────────────────────────────────────────────
function pdvTopo(c){
 const p=c.previa,t=c.busy?'disabled':'';
 const resp=`<label class="pm-fin-campo pdv-campo"><span>Responsável pela devolução *</span><select data-pdv-resp ${t}><option value="">Escolha…</option>${(Array.isArray(p.responsaveis)?p.responsaveis:[]).map(u=>`<option value="${esc(u.id)}" ${String(u.id)===c.resp?'selected':''}>${esc(u.nome||u.id)}</option>`).join('')}</select></label>`;
 const caixa=(v,rotulo,on)=>`<label class="pm-fin-caixa"><input type="checkbox" data-pdv-chegou value="${v}" ${on?'checked':''} ${t}>${rotulo}</label>`;
 const chegou=`<div class="pm-fin-campo pdv-campo" role="group" aria-label="O pacote chegou?"><span>O pacote chegou? *</span><div class="pm-fin-caixas">${caixa('sim','Sim',c.chegou===true)}${caixa('nao','Não',c.chegou===false)}</div></div>`;
 const link=pdvVideoGravado(p);
 const video=link?`<div class="pm-fin-campo pdv-campo"><span>Vídeo da devolução</span><a class="lst-link pdv-video-link" data-pdv-video-link href="${esc(link)}" target="_blank" rel="noopener noreferrer">ver vídeo</a></div>`
  :`<label class="pm-fin-campo pdv-campo"><span data-pdv-video-rotulo>Vídeo da devolução</span><input data-pdv-video value="${esc(c.video)}" maxlength="2000" placeholder="Cole o link do vídeo" autocomplete="off" ${t}></label>`;
 return `<div class="pdv-topo">${resp}${chegou}${video}</div>`;
}
function pdvOque(c,x,i){
 if(c.modo==='peca')return `<span data-pdv-oque-fixo="${i}">${esc(pdvNome(x.oque))}</span>`;
 const t=c.busy?'disabled':'';
 return `<div class="pm-fin-caixas pdv-caixas-col" role="group" aria-label="O que fazer">${PDV_OQUE.map(id=>`<label class="pm-fin-caixa"><input type="checkbox" data-pdv-oque="${i}" value="${id}" ${x.oque===id?'checked':''} ${t}>${esc(pdvNome(id))}</label>`).join('')}</div>`;
}
function pdvFabrica(c,x,i){
 const t=c.busy?'disabled':'',caixa=(v,rotulo,on)=>`<label class="pm-fin-caixa"><input type="checkbox" data-pdv-fabrica="${i}" value="${v}" ${on?'checked':''} ${t}>${rotulo}</label>`;
 return `<div class="pdv-linha" role="group" aria-label="Foi defeito de fábrica?"><span>Foi defeito de fábrica? *</span>${caixa('sim','Sim',x.fabrica===true)}${caixa('nao','Não',x.fabrica===false)}${x.fabrica===null?'<span class="pdv-falta-item">Falta</span>':''}</div>`;
}
// O cadastro da parte A (Cadastros › Pedidos › Serviços): o serviço é o NOME (o cadastro não manda id).
const pdvServicosDoCadastro=c=>(Array.isArray(c.previa?.servicos)?c.previa.servicos:[]).filter(s=>s&&typeof s.nome==='string'&&s.nome.trim());
const pdvServDe=(c,nome)=>pdvServicosDoCadastro(c).find(s=>s.nome===nome);
function pdvServicosOk(c,x){
 const nomes=Object.keys(x.serv);
 return nomes.length>0&&nomes.every(nome=>{const sv=pdvServDe(c,nome);return sv&&pdvServOk(x.serv[nome],sv.valor_maximo);});
}
function pdvServicos(c,x,i){
 const lista=pdvServicosDoCadastro(c),t=c.busy?'disabled':'';
 if(!lista.length)return `<div class="pdv-linha" data-pdv-servicos-vazio><span>Serviços *</span><span>${esc(PDV_SERV_VAZIO)}</span><span class="pdv-falta-item">Falta</span></div>`;
 const itens=lista.map(sv=>{
  const id=String(sv.nome),marcado=Object.prototype.hasOwnProperty.call(x.serv,id);
  const valor=marcado?`<span class="pdv-serv-valor">R$ <input data-pdv-serv-valor="${i}" data-pdv-serv="${esc(id)}" value="${esc(x.serv[id])}" inputmode="decimal" maxlength="14" aria-label="${esc(`Valor de ${sv.nome}`)}" ${t}> · máx. ${esc(p2Cost(sv.valor_maximo))} <span class="pdv-falta-item" data-pdv-serv-falta="${i}:${esc(id)}"${pdvServOk(x.serv[id],sv.valor_maximo)?' hidden':''}>Falta</span></span>`:'';
  return `<div class="pdv-serv"><label class="pm-fin-caixa"><input type="checkbox" data-pdv-servico="${i}" value="${esc(id)}" ${marcado?'checked':''} ${t}>${esc(sv.nome)}</label>${valor}</div>`;
 }).join('');
 return `<div class="pdv-servicos" role="group" aria-label="Serviços"><span>Serviços *${Object.keys(x.serv).length?'':' <span class="pdv-falta-item">Falta</span>'}</span>${itens}</div>`;
}
function pdvOutro(c,x,i){
 const t=c.busy?'disabled':'';
 const cad=x.produto?`<span class="pdv-produto" data-pdv-produto="${i}">${esc(x.produto.resumo)}</span> <button type="button" class="lst-link" data-pdv-cadastrar="${i}" ${t}>Alterar</button>`
  :`<button type="button" class="lst-link" data-pdv-cadastrar="${i}" ${t}>Cadastrar o produto</button>${x.outro?' <span class="pdv-falta-item">Falta</span>':''}`;
 // O "Cadastrar o produto" só com a caixinha marcada (ou com o produto já guardado).
 return `<div class="pdv-linha"><label class="pm-fin-caixa"><input type="checkbox" data-pdv-outro="${i}" ${x.outro?'checked':''} ${t}>Chegou outro produto no lugar: colocar no estoque</label></div>${x.outro||x.produto?`<div class="pdv-linha">${cad}</div>`:''}`;
}
function pdvArmazens(c,x,i){
 const pc=x.info,lista=pdvArmazensDe(pc.armazens,pc.celular===true),t=c.busy?'disabled':'';
 const caixas=lista.map(a=>`<label class="pm-fin-caixa"><input type="checkbox" data-pdv-arm="${i}" value="${esc(a.armazem)}" ${x.armazem===a.armazem?'checked':''} ${t}>${esc(pdvArmTexto(a))}</label>`).join('');
 const estado=String(pc.estoque??pc.estado??'').toLowerCase();
 const frase=pc.aviso?String(pc.aviso).replace(/([^.!?])$/,'$1.'):['inativo','excluido','excluído'].includes(estado)?`${pc.codigo} está ${estado==='inativo'?'inativo':'excluído'}. Ao salvar ele volta ativo, com Vendas = Sim, no mesmo código.`:'';
 const volta=frase?`<p class="pm-fin-aviso" data-pdv-volta="${i}">${esc(frase)}</p>`:'';
 return `<div class="pdv-linha" role="group" aria-label="Armazém"><span>Armazém *</span>${caixas||'<span>Nenhum armazém ativo.</span>'}${x.armazem===null?'<span class="pdv-falta-item">Falta</span>':''}</div>${volta}`;
}
// O que a peça cobra no chamado (só prévia): Manutenção = a soma dos serviços; Perdimento e Problemas = o custo.
function pdvCobra(c,x){
 if(x.oque===PDV_MANUTENCAO)return Object.entries(x.serv).reduce((s,[,v])=>{const n=pdvValor(v);return s+(n>0?n:0);},0);
 if(x.oque===PDV_PERDIMENTO||x.oque===PDV_PROBLEMAS){const n=Number(x.info.custo);return Number.isFinite(n)&&n>0?n:0;}
 return 0;
}
// A regra da parte B (valor_a_cobrar): Manutenção e Perdimento com o pacote aqui cobram se não foi de fábrica; Perdimento
// sem o pacote e Problemas cobram o custo; Resolvido e Entregue, nada.
const pdvCobraPeca=(c,x)=>pdvPedeFabrica(c,x)?x.fabrica===false:x.oque===PDV_PERDIMENTO||x.oque===PDV_PROBLEMAS;
function pdvEfeito(c,x){
 const pc=x.info,plat=pdvPlataforma(c);
 if(x.oque===PDV_RESOLVIDO){
  const a=pdvArmazensDe(pc.armazens,pc.celular===true).find(a=>a.armazem===x.armazem);
  return a?`Entrada de 1 no ${pc.codigo}, no armazém ${pdvArmNome(a)}. Sem chamado.`:'Volta ao mesmo código, no armazém escolhido. Sem chamado.';
 }
 if(x.oque===PDV_PERDIMENTO&&!pdvPedeFabrica(c,x)){const v=pdvCobra(c,x);return `Abre chamado na ${plat} cobrando ${v>0?brl(v):'o custo'} (custo).`;}
 if(x.oque===PDV_MANUTENCAO||x.oque===PDV_PERDIMENTO){
  if(x.fabrica===true)return 'Defeito de fábrica: sem chamado.';
  if(x.fabrica===false){const v=pdvCobra(c,x),de=x.oque===PDV_MANUTENCAO?'serviços':'custo';return v>0?`Abre chamado na ${plat} cobrando ${brl(v)} (${de}).`:`Abre chamado na ${plat} cobrando ${x.oque===PDV_MANUTENCAO?'os serviços':'o custo'}.`;}
  return 'De fábrica não abre chamado; senão, abre chamado cobrando.';
 }
 if(x.oque===PDV_PROBLEMAS){const v=pdvCobra(c,x);return `Abre chamado na ${plat} cobrando ${v>0?brl(v):'o custo'} (custo).`;}
 if(x.oque===PDV_ENTREGUE)return 'Nada no estoque, sem chamado.';
 return '';
}
function pdvDetalhe(c,x,i){
 if(!x.oque)return '<span class="pm-fin-escolha">Escolha o que fazer</span>';
 const partes=[];
 if(pdvPedeFabrica(c,x))partes.push(pdvFabrica(c,x,i));
 if(x.oque===PDV_MANUTENCAO)partes.push(pdvServicos(c,x,i));
 if(pdvPodeOutro(c,x))partes.push(pdvOutro(c,x,i));
 if(x.oque===PDV_RESOLVIDO)partes.push(pdvArmazens(c,x,i));
 partes.push(`<p class="pdv-efeito" data-pdv-efeito="${i}">${esc(pdvEfeito(c,x))}</p>`);
 return partes.join('');
}
function pdvTabela(c){
 const linhas=c.pecas.map((x,i)=>`<tr data-pdv-peca="${i}" data-pdv-codigo="${esc(x.info.codigo)}"><td class="pm-fin-produto">${esc(x.info.nome||pvDash)}</td><td class="pv-mono">${esc(x.info.codigo)}</td><td class="pv-right">${esc(pdvDinheiro(x.info.custo))}</td><td>${pdvOque(c,x,i)}</td><td class="pdv-detalhe">${pdvDetalhe(c,x,i)}</td></tr>`).join('');
 return `<table class="pm-fin-tabela pdv-tabela" data-pdv-tabela><colgroup><col class="pdv-c-peca"><col class="pdv-c-cod"><col class="pdv-c-custo"><col class="pdv-c-oque"><col></colgroup><thead><tr><th>Peça</th><th>Código</th><th class="pv-right">Custo</th><th>O que fazer *</th><th>Detalhe</th></tr></thead><tbody>${linhas||'<tr><td colspan="5">Nenhuma peça neste pedido.</td></tr>'}</tbody></table>`;
}
function pdvNao(c){
 const caixas=PDV_NAO.map(([id,dica])=>{
  const trav=!dica,off=trav||c.busy?'disabled':'';
  return `<label class="pm-fin-caixa${trav?' is-off':''}"${trav?pvTip(PDV_TRAVADO_NAO):''}><input type="checkbox" data-pdv-aconteceu value="${id}" ${c.aconteceu===id?'checked':''} ${off}>${esc(pdvNome(id))} <small>(${esc(dica||PDV_TRAVADO_NAO)})</small></label>`;
 }).join('');
 return `<div class="pm-fin-campo pdv-campo pdv-nao" role="group" aria-label="O que aconteceu?" data-pdv-nao><span>O que aconteceu? *</span><div class="pm-fin-caixas pdv-caixas-col">${caixas}</div></div>`;
}
// O quadro "Ao salvar" (prévia ao vivo; quem decide é o servidor).
function pdvResumo(c){
 const r={situacao:null,partes:[],total:0,fabrica:false,pior:false};
 if(c.modo==='devolucao'&&c.chegou===false){
  r.situacao=c.aconteceu;
  if(c.aconteceu===PDV_PERDIMENTO||c.aconteceu===PDV_PROBLEMAS)for(const x of c.pecas){const n=Number(x.info.custo);if(Number.isFinite(n)&&n>0){r.partes.push(`${x.info.codigo} ${brl(n)}`);r.total+=n;}}
  if(r.partes.length)r.partes=[`${pdvNome(c.aconteceu)}: ${r.partes.join(' + ')} (custo)`];
  return r;
 }
 if(c.modo==='devolucao'&&c.chegou!==true)return r;
 r.pior=true;
 r.situacao=pdvPior([...c.pecas.map(x=>x.oque||PDV_AGUARDANDO),...c.outras]);
 for(const x of c.pecas){
  if(pdvPedeFabrica(c,x)&&x.fabrica===true)r.fabrica=true;
  if(!pdvCobraPeca(c,x))continue;
  const v=pdvCobra(c,x);if(!(v>0))continue;
  if(x.oque===PDV_MANUTENCAO){
   const servs=Object.entries(x.serv).map(([nome,t])=>{const n=pdvValor(t),sv=pdvServDe(c,nome);return n>0&&sv?`${sv.nome} ${brl(n)}`:'';}).filter(Boolean);
   r.partes.push(`${servs.join(' + ')} (${x.info.codigo})`);
  }else r.partes.push(`${pdvNome(x.oque)} ${x.info.nome||''} ${brl(v)} (${x.info.codigo}, custo)`.replace(/\s+/g,' '));
  r.total+=v;
 }
 return r;
}
function pdvAoSalvar(c){
 const r=pdvResumo(c),linhas=[];
 linhas.push(`<li data-pdv-ao-situacao>Situação do pedido: <strong>${esc(r.situacao?pdvNome(r.situacao):pvDash)}</strong>${r.pior?' · a pior das peças':''}</li>`);
 if(r.total>0){
  linhas.push(`<li data-pdv-ao-chamado>Um chamado só, na ${esc(pdvPlataforma(c))}: ${esc(r.partes.join(' + '))} = <strong>${esc(brl(Math.round(r.total*100)/100))}</strong></li>`);
  linhas.push(`<li data-pdv-ao-reembolso>${esc(PDV_REEMBOLSO)}</li>`);
 }else linhas.push(`<li data-pdv-ao-chamado>${r.fabrica?'Defeito de fábrica: sem chamado.':'Sem chamado.'}</li>`);
 return `<section class="pdv-ao-salvar" data-pdv-ao-salvar><h3>Ao salvar</h3><ul>${linhas.join('')}</ul></section>`;
}
function pdvFalta(c){
 const p=c.previa;if(!p)return [];
 const f=[];
 if(c.modo==='devolucao'){
  if(!c.resp)f.push('Responsável');
  if(c.chegou===null)f.push('O pacote chegou?');
  // 17/12/2026: o vídeo é opcional; o que foi digitado e não é link ainda trava (o servidor recusaria).
  if(c.chegou===true&&!pdvVideoGravado(p)&&c.video.trim()&&!pvLinkOk(c.video.trim()))f.push('Vídeo da devolução (link)');
  if(c.chegou===false&&!c.aconteceu)f.push('O que aconteceu?');
 }
 if(c.modo==='peca'||c.chegou===true){
  if(!c.pecas.length)f.push('peças');
  for(const x of c.pecas){
   const cod=x.info.codigo;
   if(!x.oque){f.push(`O que fazer (${cod})`);continue;}
   if(pdvPedeFabrica(c,x)&&x.fabrica===null)f.push(`Foi defeito de fábrica? (${cod})`);
   if(x.oque===PDV_MANUTENCAO&&!pdvServicosOk(c,x))f.push(`Serviços (${cod})`);
   if(pdvPodeOutro(c,x)&&x.outro&&!x.produto)f.push(`Cadastrar o produto (${cod})`);
   if(x.oque===PDV_RESOLVIDO&&x.armazem===null)f.push(`Armazém (${cod})`);
  }
 }
 return f;
}
// O "pode_salvar" da prévia é da rota Salvar (a devolução inteira); no modo peça quem decide é o POST da situação.
const pdvBarrado=c=>!!c.previa&&(c.previa.estoque_ok===false||c.modo==='devolucao'&&c.previa.pode_salvar===false);
const pdvPronto=c=>!!c.previa&&!c.busy&&!pdvBarrado(c)&&!pdvFalta(c).length;
const PDV_ESTOQUE_FORA='Não foi possível ler o Estoque agora (custo e armazéns ficam vazios): nada pode ser salvo. Feche e abra de novo em instantes.';
function pdvCorpo(c){
 const p=c.previa;
 if(!p)return c.estado==='erro'?`<p class="pm-fin-nota" data-pdv-erro-ler>${esc(PDV_ERRO_LER)} <button type="button" class="lst-link" data-pdv-tentar>Tentar de novo</button></p>`:'<p class="pm-fin-nota">Carregando…</p>';
 const partes=[];
 if(c.modo==='devolucao'&&p.pode_salvar===false)partes.push(`<p class="pm-fin-aviso" data-pdv-nao-salva>${esc(p.motivo||'Esta devolução não pode ser salva agora.')}</p>`);
 if(p.estoque_ok===false)partes.push(`<p class="pm-fin-aviso" data-pdv-estoque-fora>${esc(PDV_ESTOQUE_FORA)}</p>`);
 if(c.modo==='devolucao')partes.push(pdvTopo(c));
 if(c.modo==='peca'||c.chegou===true)partes.push(pdvTabela(c));
 if(c.modo==='devolucao'&&c.chegou===false)partes.push(pdvNao(c));
 if(c.modo==='peca'||c.chegou!==null)partes.push(pdvAoSalvar(c));
 return partes.join('');
}
// Só o que depende do que foi digitado (o cursor fica no campo): o "Falta" de cada serviço, o efeito, o quadro e o pé.
function pdvAtualizar(c){
 const d=c.dialog;if(!d.isConnected)return;
 c.pecas.forEach((x,i)=>{
  for(const [nome,t] of Object.entries(x.serv)){const sv=pdvServDe(c,nome),el=d.querySelector(`[data-pdv-serv-falta="${pvSel(`${i}:${nome}`)}"]`);if(el)el.hidden=!!sv&&pdvServOk(t,sv.valor_maximo);}
  const ef=d.querySelector(`[data-pdv-efeito="${i}"]`);if(ef)ef.textContent=pdvEfeito(c,x);
 });
 const ao=d.querySelector('[data-pdv-ao-salvar]');if(ao)ao.outerHTML=pdvAoSalvar(c);
 const rot=d.querySelector('[data-pdv-video-rotulo]');if(rot)rot.textContent='Vídeo da devolução';
 const falta=pdvFalta(c);
 d.querySelector('[data-pdv-falta]').textContent=c.previa&&falta.length?`Falta: ${falta.join(', ')}.`:'';
 const ir=d.querySelector('[data-pdv-salvar]');ir.disabled=!pdvPronto(c);ir.textContent=c.busy?'Salvando…':'Salvar';
 d.querySelector('[data-pdv-cancelar]').disabled=c.busy;d.querySelector('[data-pdv-fechar]').disabled=c.busy;
}
function pdvFocoDe(el){
 for(const attr of ['data-pdv-chegou','data-pdv-oque','data-pdv-fabrica','data-pdv-servico','data-pdv-arm','data-pdv-aconteceu'])if(el.hasAttribute?.(attr))return `[${attr}="${pvSel(el.getAttribute(attr))}"][value="${pvSel(el.value)}"]`;
 for(const attr of ['data-pdv-outro','data-pdv-resp','data-pdv-video'])if(el.hasAttribute?.(attr))return `[${attr}="${pvSel(el.getAttribute(attr))}"]`;
 if(el.hasAttribute?.('data-pdv-serv-valor'))return `[data-pdv-serv-valor="${pvSel(el.dataset.pdvServValor)}"][data-pdv-serv="${pvSel(el.dataset.pdvServ)}"]`;
 return '';
}
function pdvDesenhar(c,foco=''){
 const d=c.dialog;if(!d.isConnected)return;
 const a=document.activeElement,sel=foco||(a&&a!==d&&d.contains(a)?pdvFocoDe(a):'');
 d.dataset.busy=c.busy?'1':'';
 d.querySelector('[data-pdv-sub]').textContent=pdvSub(c);
 d.querySelector('[data-pdv-corpo]').innerHTML=pdvCorpo(c);
 pdvAtualizar(c);
 if(c.busy){d.focus();return;}
 if(sel){const el=d.querySelector(sel);if(el&&!el.disabled)el.focus();}
}
function pdvMudou(c,t){
 if(c.busy||!c.previa)return;
 const i=k=>Number(t.getAttribute(k)),x=k=>c.pecas[i(k)];
 if(t.matches('[data-pdv-resp]'))c.resp=t.value;
 else if(t.matches('[data-pdv-chegou]')){
  c.chegou=t.checked?t.value==='sim':null;
  // A saída escolhida no painel (Perdimento serve aos dois lados) entra no lado escolhido.
  const pre=Number(c.preset);
  if(pre===PDV_PERDIMENTO){if(c.chegou===false&&!c.aconteceu)c.aconteceu=pre;if(c.chegou===true)for(const y of c.pecas)if(!y.oque)y.oque=pre;}
 }
 else if(t.matches('[data-pdv-aconteceu]'))c.aconteceu=t.checked?Number(t.value):null;
 else if(t.matches('[data-pdv-oque]')){const y=x('data-pdv-oque');if(y)y.oque=t.checked?Number(t.value):null;}
 else if(t.matches('[data-pdv-fabrica]')){const y=x('data-pdv-fabrica');if(y)y.fabrica=t.checked?t.value==='sim':null;}
 else if(t.matches('[data-pdv-servico]')){const y=x('data-pdv-servico');if(y){if(t.checked)y.serv[t.value]=y.serv[t.value]??'';else delete y.serv[t.value];}}
 else if(t.matches('[data-pdv-arm]')){const y=x('data-pdv-arm');if(y)y.armazem=t.checked?t.value:null;}
 else if(t.matches('[data-pdv-outro]')){const y=x('data-pdv-outro');if(y)y.outro=t.checked;}
 else if(t.matches('[data-pdv-video],[data-pdv-serv-valor]')){pdvDigitou(c,t);return;}
 else return;
 pdvDesenhar(c);
}
function pdvDigitou(c,t){
 if(c.busy||!c.previa)return;
 if(t.matches?.('[data-pdv-video]'))c.video=t.value;
 else if(t.matches?.('[data-pdv-serv-valor]')){const y=c.pecas[Number(t.dataset.pdvServValor)];if(y&&Object.prototype.hasOwnProperty.call(y.serv,t.dataset.pdvServ))y.serv[t.dataset.pdvServ]=t.value;}
 else return;
 pdvAtualizar(c);
}
function pdvFechar(c){
 if(c.busy)return;
 c.seq++;const d=c.dialog;
 document.getElementById('pdv-produto')?.remove();
 if(d.isConnected){actionKeysDrop(d.dataset.idemScope);d.remove();}
 if(pdv===c)pdv=null;
 if(c.origem?.isConnected)c.origem.focus();
}

// ─── O envio ─────────────────────────────────────────────────────────────────────────────────────
// O que cada peça leva (os nomes do contrato da parte B): o "O que fazer" e só os dados que ele pede.
function pdvDadosDaPeca(c,x){
 return {
  fabrica:pdvPedeFabrica(c,x)?x.fabrica:null,
  servicos:x.oque===PDV_MANUTENCAO?Object.entries(x.serv).map(([nome,t])=>({nome,valor:pdvValor(t)})):[],
  armazem:x.oque===PDV_RESOLVIDO?x.armazem:null,
  produto_veio:pdvPodeOutro(c,x)&&x.outro&&x.produto?{...x.produto.corpo,armazem:x.produto.armazem}:null};
}
function pdvCorpoEnvio(c){
 if(c.modo==='peca'){
  const pecas=c.pecas.map(x=>({peca:pdvPecaRef(x.info),...pdvDadosDaPeca(c,x)}));
  // A Entrada que ficou em dúvida (503 com `retomar`) volta no Salvar seguinte: o Estoque não lança +1 de novo.
  return {de:Number(c.de),para:Number(c.para),observacao:c.observacao.trim()||null,...(c.uma?{peca:pdvPecaRef(c.pecas[0].info)}:{}),pecas,...(c.retomar?{retomar:c.retomar}:{})};
 }
 const video=c.chegou===true?(pdvVideoGravado(c.previa)||(pvLinkOk(c.video.trim())?c.video.trim():null)):null;
 return {responsavel_id:c.resp,chegou:c.chegou,video,o_que_aconteceu:c.chegou===false?c.aconteceu:null,
  pecas:c.chegou===true?c.pecas.map(x=>({chave:x.info.chave,situacao_id:x.oque,...pdvDadosDaPeca(c,x)})):[],...(c.retomar?{retomar:c.retomar}:{})};
}
// O POST com a Idempotency-Key da janela (a mesma no reenvio do MESMO envio; só o 2xx a descarta), como o Finalizar.
// O `retomar` não muda a chave: o reenvio depois da dúvida é o MESMO envio (a parte B confere a repetição por ela).
async function pdvPost(url,body,scope){
 const {retomar:_retomar,...semRetomar}=body||{};
 const assinatura=davinciSignature(url,semRetomar);
 const headers={'Content-Type':'application/json',Accept:'application/json','Idempotency-Key':actionKey(assinatura,scope)};
 let r;
 try{r=await fetch(url,{method:'POST',credentials:'same-origin',headers,body:JSON.stringify(body)});}
 catch(_){const e=actionError(actionUncertain,true);e.semResposta=true;throw e;}
 let d=null;try{d=await r.json();}catch(_){}
 if(r.ok){actionKeyDone(assinatura);return d||{};}
 let texto;
 if(r.status===401)texto='Sua sessão terminou. Entre de novo no DaVinci.';
 else if(r.status===403)texto=d?.detail?.message||'Você não tem acesso a esta ação.';
 else texto=davinciErrorText(d,r.status,true);
 const erro=actionError(texto,texto===actionUncertain);erro.code=d?.detail?.code||'';erro.retomar=d?.detail?.retomar||null;
 // Sem a recusa do servidor (proxy 502/504, erro 500, sessão): não se sabe o que houve, como a falha de rede.
 // Guardar o `retomar` é sempre seguro: a parte B nunca desfaz a Entrada da chave retomada.
 erro.semResposta=!d?.detail?.code;throw erro;
}
// A linha acompanha sem reler: a Situação (e o nome dela) e a data na coluna Devolução.
function pdvNaLinha(c,r){
 const v=c.venda,s=r?.situacao;
 if(s&&s.id!==undefined&&s.id!==null){
  v.bling_situation=s.id;
  if(storeSales)storeSales.situations={...(storeSales.situations||{}),[String(s.id)]:s.nome||pdvNome(s.id)};
 }
 if(c.modo==='devolucao'){const em=r?.devolucao_em||new Date().toISOString();pvExp={...pvExp,pedidos:{...pvExp.pedidos,[c.numero]:{...(pvExp.pedidos[c.numero]||{}),devolucao_em:em}}};if(typeof pvTodosVelho==='function')pvTodosVelho('expedicao');} // M-913: o Filtrar também
 if(pvOnList())pvRender();
}
async function pdvSalvar(c){
 if(!pdvPronto(c))return;
 const d=c.dialog,url=c.modo==='peca'?`/api/pedidos-venda/${encodeURIComponent(c.numero)}/situacao`:`/api/pedidos-venda/${encodeURIComponent(c.numero)}/devolucao`;
 const body=pdvCorpoEnvio(c);
 c.busy=true;pdvErro(c,'');pdvDesenhar(c);
 try{
  const r=await pdvPost(url,body,d.dataset.idemScope);
  c.busy=false;d.dataset.busy='';
  if(d.isConnected){actionKeysDrop(d.dataset.idemScope);d.remove();}
  document.getElementById('pdv-produto')?.remove();
  if(pdv===c)pdv=null;
  pdvNaLinha(c,r);
  // M-1049: nos avisos (texto puro), o nome da plataforma + o nº dela; a rota e a chave seguem com o c.numero.
  const nome=r?.situacao?.nome||pdvNome(r?.situacao?.id),n=pvPedidoTexto(c.venda)||c.numero;
  if(c.modo==='peca'){const cods=c.pecas.map(x=>x.info.codigo).join(', ');message(`Pedido ${n}: ${cods} em ${pdvNome(c.para)}.${nome?` Situação do pedido: ${nome}.`:''}`);}
  else message(r?.mensagem||(nome?PDV_MSG(n,nome):`Devolução do pedido ${n} salva.`));
  // O chamado da parte C: deu erro no sistema → a frase dela (as peças ficaram gravadas).
  if(r?.chamado?.acao==='erro'&&r.chamado.texto)message(String(r.chamado.texto),true);
  if(c.depois)c.depois(r);
  else if(typeof pvPainel!=='undefined'&&pvPainel?.tipo==='situacoes'&&pvNumeroDe(pvPainel.venda)===c.numero&&typeof pvLerSituacoes==='function')pvLerSituacoes(pvPainel);
 }catch(err){
  c.busy=false;
  // Só a última recusa vale: sem `retomar` nela, a Entrada do próximo Salvar vai com chave nova (foi desfeita).
  // A resposta que não chegou ou não é uma recusa do servidor (rede, proxy, 500) não diz nada: o `retomar` fica.
  if(!err.semResposta)c.retomar=err.retomar||null;
  if(!d.isConnected){d.dataset.busy='';message(err.message,true);return;}
  pdvErro(c,err.message);pdvDesenhar(c,'[data-pdv-salvar]');
 }
}

// ─── O produto que veio no lugar (Perdimento) ────────────────────────────────────────────────────
// O formulário do Novo produto (product-list.js) sem o Salvar dele: o Código "sai na sequência" (vazio e travado: o
// servidor dá o próximo da série, sem tag), Vendas = Sim, e o Armazém* (a regra do Resolvido: celular sem .cd/.dv).
// "Salvar e dar entrada" só guarda na janela da devolução; a gravação é a do Salvar de lá.
const PDV_PROD_TITULO='Cadastrar o produto que veio na devolução';
const pdvProdCelular=(x,c2)=>x.info.celular===true||/celular/i.test(String(p2NovoCentro(c2)?.nome||''));
function pdvProdArmazens(c,x,c2){
 const base=Array.isArray(c.previa?.armazens)&&c.previa.armazens.length?c.previa.armazens:x.info.armazens;
 return pdvArmazensDe(base,pdvProdCelular(x,c2));
}
function pdvProdFalta(c,x,c2){
 const f=p2NovoFalta(c2).filter(r=>r!=='Formato'&&r!=='Código (SKU)');
 if(c2.armazem===null||!pdvProdArmazens(c,x,c2).some(a=>a.armazem===c2.armazem))f.push('Armazém');
 return f;
}
function pdvProdDesenhar(c,x,c2){
 const d=c2.dialog;if(!d.isConnected)return;
 p2NovoDraw(c2);
 d.querySelector('[data-novo-formato]').value='Simples';
 d.querySelector('[data-novo-grupo=envio]').hidden=true;
 const lista=pdvProdArmazens(c,x,c2);
 if(c2.armazem!==null&&!lista.some(a=>a.armazem===c2.armazem))c2.armazem=null;
 d.querySelector('[data-pdv-prod-arm]').innerHTML=lista.length?lista.map(a=>`<label class="pm-fin-caixa"><input type="checkbox" data-pdv-prod-arm-opcao value="${esc(a.armazem)}" ${c2.armazem===a.armazem?'checked':''}>${esc(pdvArmTexto(a))}</label>`).join(''):'<p class="p2-novo-nota">Nenhum armazém ativo.</p>';
 const falta=pdvProdFalta(c,x,c2);
 d.querySelector('[data-novo-falta]').textContent=falta.length?`Falta preencher: ${falta.join(', ')}.`:'';
 const ir=d.querySelector('[data-novo-save]');ir.disabled=falta.length>0;ir.textContent='Salvar e dar entrada';
}
function pdvProdutoAbrir(c,i){
 const x=c.pecas[i];if(!x||c.busy||typeof p2NovoHtml!=='function')return;
 const d=openProductDialog('pdv-produto',esc(PDV_PROD_TITULO),p2NovoHtml());
 d.classList.add('p2-novo-dialog','pdv-produto-dialog');
 const sku=d.querySelector('[name=sku]');sku.value='';sku.placeholder='sai na sequência';sku.disabled=true;sku.title=`O código sai na sequência ao salvar a devolução, sem tag${x.info.codigo_sugerido?` (provável: ${x.info.codigo_sugerido})`:''}.`;
 const rot=d.querySelector('[data-novo-rotulo=sku]');if(rot)rot.textContent='Código (SKU)';
 const arm=document.createElement('section');arm.className='p2-novo-grupo';arm.dataset.novoGrupo='armazem';
 arm.innerHTML='<h3>ARMAZÉM *</h3><div class="p2-novo-campos pm-fin-caixas" role="group" aria-label="Armazém" data-pdv-prod-arm></div>';
 d.querySelector('[data-novo-grupo=envio]').before(arm);
 const antes=x.produto?.campos||{};
 const c2={dialog:d,campos:Object.fromEntries(P2_NOVO_CAMPOS.map(k=>[k,k==='sku'?'':String(antes[k]??'')])),opcoes:null,previa:null,previaErro:'',seq:0,timer:0,busy:false,travado:false,armazem:x.produto?.armazem??null};
 for(const [k,v] of Object.entries(c2.campos)){const el=d.querySelector(`input[name=${k}]`);if(el&&k!=='sku')el.value=v;}
 d.addEventListener('input',e=>{
  const nome=e.target.name;if(!P2_NOVO_CAMPOS.includes(nome)||nome==='sku')return;
  c2.campos[nome]=e.target.value;
  if(nome==='centro_custo_id')p2NovoCentroMudou(c2);
  pdvProdDesenhar(c,x,c2);
 });
 d.addEventListener('change',e=>{
  const t=e.target;if(!t.matches?.('[data-pdv-prod-arm-opcao]'))return;
  c2.armazem=t.checked?t.value:null;pdvProdDesenhar(c,x,c2);
 });
 d.addEventListener('click',e=>{
  if(e.target.closest('[data-novo-cancel]')){d.remove();c.dialog.querySelector(`[data-pdv-cadastrar="${i}"]`)?.focus();return;}
  if(!e.target.closest('[data-novo-save]')||pdvProdFalta(c,x,c2).length)return;
  const corpo=p2NovoCorpo(c2);delete corpo.sku;corpo.kind='simple';
  const a=pdvProdArmazens(c,x,c2).find(y=>y.armazem===c2.armazem);
  x.produto={corpo,armazem:c2.armazem,campos:{...c2.campos},resumo:`${corpo.name} · custo ${brl(corpo.cost_price)} · armazém ${a?pdvArmNome(a):c2.armazem}`};
  x.outro=true;d.remove();pdvDesenhar(c,`[data-pdv-cadastrar="${i}"]`);
 });
 d.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();d.remove();}});
 pdvProdDesenhar(c,x,c2);
 p2NovoLer(c2).then(()=>pdvProdDesenhar(c,x,c2));
 d.querySelector('[name=name]')?.focus();
 return d;
}
