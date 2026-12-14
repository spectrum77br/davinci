'use strict';
// ─── Pedidos › painel "Envio do pedido": a etiqueta do envio próprio pelo Melhor Envio (14/12/2026) ─
// Pedido do dono em 13/12/2026 23h ("o sistema de melhor envio dentro do nosso sistema davinci, com a api dele, para
// ficar o mesmo jeito de dentro do bling ... sempre em sedex correios, valor declarado de 1000, peso 0,500, 15 por 15
// por 15 ... autorizada, depois leva para comprar etiqueta, e depois sai a etiqueta"). Nasceu como uma subaba com a
// lista dos envios; em 14/12/2026, com os prints: "nao e para ter uma sub aba ... cliquei em envio proprio ja aparece
// as informações ... precisamos fazer tudo na aba que abre em envio proprio". Então: o clique no Envio de um pedido de
// envio próprio abre o painel do lado (pedidos2-paineis.js) e, embaixo da Situação, está o envio inteiro (as etapas
// Preenchido → Cotado → Autorizado → No carrinho → Comprado → Etiqueta gerada → Impressa → Rastreio, o pacote, o frete,
// o destinatário, o remetente, a nota, os produtos e o histórico), com os botões da etapa fixos no pé do painel. O
// envio vai como o do Bling: não comercial, sem a nota, e com um remetente só para todas as contas.
// Tudo vem do DaVinci (routers/melhor_envio_envios.py, GET/PUT/POST /api/pedidos-venda/melhor-envio/<pedido>…), que
// fala com o Melhor Envio e confere a etapa, a permissão, a cerca e as travas. Aqui só o formulário e os botões que a
// resposta (`acoes` e `pode`) libera.
// Quem vê: o Pedidos inteiro, sempre; o de consulta, quem tem a linha "Pedidos — Envios Melhor Envio" dos grupos
// (nivel.js, erpPessoa.melhorEnvio). Comprar a etiqueta é a linha de baixo (melhor_envio_comprar); autorizar acima do
// frete projetado, só o administrador. Quem não tem vê o painel do Envio como sempre foi. Os atributos daqui: data-pme-*.
// 14/12/2026, depois da 1ª compra: "quando eu clicar em imprimir e sair a etiqueta, ja colocar em digitação ... para o
// pessoal imprimir a etiqueta, e coloque valor do melhor envio tbm" (o saldo da conta). O Imprimir do DaVinci passa o
// pedido para Em digitação (`pessoal` na resposta) e o pé do painel mostra o saldo a quem compra (GET …/saldo).
const PME_ROTA='/api/pedidos-venda/melhor-envio';
// Os campos do endereço, na ordem da tela (as chaves são as do Melhor Envio; services/melhor_envio_fluxo.limpar_endereco).
const PME_ENDERECO=[['name','Nome'],['document','CPF'],['company_document','CNPJ'],['phone','Telefone'],['email','E-mail'],['postal_code','CEP'],['address','Endereço'],['number','Número'],['complement','Complemento'],['district','Bairro'],['city','Cidade'],['state_abbr','UF']];
// Quantas das 12 colunas da grade cada campo ocupa no painel de 480px.
const PME_LARGURA={name:12,document:6,company_document:6,phone:6,email:6,postal_code:4,address:8,number:4,complement:8,district:6,city:4,state_abbr:2};
// O remetente tem um documento só, como no Bling (o CPF de quem envia; um CNPJ também serve), sem inscrição estadual.
const PME_REMETENTE=PME_ENDERECO.filter(([k])=>k!=='company_document').map(([k,r])=>[k,k==='document'?'CPF ou CNPJ':r]);
const PME_CAIXA=[['altura','Altura (cm)'],['largura','Largura (cm)'],['comprimento','Comprimento (cm)'],['peso','Peso (kg)']];
// Na tela, os números como no Brasil (vírgula); no DaVinci, com ponto (pmeNumero).
const PME_PADRAO={servico_id:2,altura:'15',largura:'15',comprimento:'15',peso:'0,500',valor_declarado:'1000,00'};
const PME_SERVICOS=[[2,'SEDEX (Correios)'],[1,'PAC (Correios)']];
const PME_ETAPAS_FABRICA=[['rascunho','Preenchido'],['cotado','Cotado'],['autorizado','Autorizado'],['no_carrinho','No carrinho'],['comprado','Comprado'],['etiqueta_gerada','Etiqueta gerada'],['impressa','Impressa'],['postado','Rastreio']];

// ─── Estado ──────────────────────────────────────────────────────────────────────────────────────
const pmePodeVer=()=>!pvConsulta()||erpPessoa?.melhorEnvio===true;
const pmeServe=(venda,envio)=>envio?.modo==='proprio'&&/^\d{1,20}$/.test(pvNumeroDe(venda))&&pmePodeVer();
// O envio mora no painel aberto (p.me), um por abertura: a resposta que chega depois escreve no dela, e a tela só
// desenha o do painel de agora. Assim a de um pedido nunca aparece (nem compra) no painel de outro.
// `form` = o que está na tela (digitar não se perde num redesenho); `base` = o formulário como o DaVinci o tem;
// `ocupado` = a ação em curso (os campos e os botões esperam); `padrao` = "Guardar como remetente padrão"; `saldo` = o da
// conta do Melhor Envio ({estado: 'lendo'|'ok'|'erro', valor}), lido à parte: o painel não espera por ele.
const pmeNovo=numero=>({numero:String(numero),estado:'',dados:null,erro:'',form:null,base:'',ocupado:'',padrao:false,pdf:'',voltou:false,saldo:null});
const pmeAtual=()=>pvPainel?.tipo==='envio'?pvPainel.me||null:null;
const pmeNaTela=m=>!!m&&pmeAtual()===m;
const pmeDesenhar=m=>{if(pmeNaTela(m))pvPainelDesenhar();};
const pmeUrl=(m,acao='')=>`${PME_ROTA}/${encodeURIComponent(m.numero)}${acao?`/${acao}`:''}`;
const pmePode=m=>m.dados?.pode||{};
const pmeAcoes=m=>Array.isArray(m.dados?.acoes)?m.dados.acoes:[];
const pmeEdita=m=>pmeAcoes(m).includes('salvar')&&pmePode(m).editar===true;
const pmeTravado=m=>!!m.ocupado||!pmeEdita(m);
// O pedido nas janelas: o número do marketplace, que é o título do painel, e o do sistema.
const pmePedido=m=>{const mk=String(m.dados?.pedido?.pedido_marketplace||'');return mk&&mk!==m.numero?`${mk} (${m.numero})`:m.numero;};

// ─── Leitura e gravação ──────────────────────────────────────────────────────────────────────────
async function pmePedir(method,url,body){
 let r;
 try{r=await fetch(url,{method,credentials:'same-origin',headers:{Accept:'application/json',...(body?{'Content-Type':'application/json'}:{})},...(body?{body:JSON.stringify(body)}:{})});}
 catch(_){throw new Error('Sem resposta do DaVinci. Tente de novo.');}
 let d=null;try{d=await r.json();}catch(_){}
 if(r.ok)return d||{};
 const detalhe=d&&typeof d.detail==='object'&&d.detail?d.detail:null;
 const texto=r.status===401?'Sua sessão terminou. Entre de novo no DaVinci.':detalhe?.message||(r.status===403?'Sem a permissão Envios Melhor Envio no DaVinci.':r.status===404?'Pedido não encontrado.':davinciErrorText(d,r.status,false));
 throw Object.assign(new Error(texto),{detalhe,status:r.status,code:detalhe?.code||''});
}
// O formulário a partir da resposta: o envio gravado ou, sem ele, a sugestão (o pedido e o remetente padrão). O
// rascunho gravado com o remetente em branco recebe o padrão ao abrir: o remetente é um só, o padrão, seja qual for a
// empresa da nota (dono, 14/12/2026: "com base igual a do bling").
const pmeEndDe=x=>Object.fromEntries(PME_ENDERECO.map(([k])=>[k,String(x?.[k]??'')]));
const pmeRemDe=x=>{const r=pmeEndDe(x);r.document=r.document||r.company_document;r.company_document='';return r;};
const pmeEndVazio=x=>!Object.values(x||{}).some(v=>String(v??'').trim());
function pmeFormDe(d){
 const e=d?.envio,s=d?.sugestao||{},b=e||s;
 return {servico_id:Number(b.servico_id)||PME_PADRAO.servico_id,altura:String(b.altura??PME_PADRAO.altura),largura:String(b.largura??PME_PADRAO.largura),
  comprimento:String(b.comprimento??PME_PADRAO.comprimento),peso:b.peso==null?PME_PADRAO.peso:pmeVirgula(b.peso),valor_declarado:b.valor_declarado==null?PME_PADRAO.valor_declarado:pmeVirgula(b.valor_declarado),
  destinatario:pmeEndDe(b.destinatario),remetente:pmeRemDe(pmeEndVazio(b.remetente)?s.remetente:b.remetente),nf_chave:String(e?.nf_chave||s.nf_chave||''),
  produtos:(Array.isArray(b.produtos)?b.produtos:[]).map(p=>({name:String(p?.name||''),quantity:Number(p?.quantity)||1,unitary_value:String(p?.unitary_value??'0')}))};
}
// "1.000" no valor declarado é mil (o ponto de milhar); no peso, "0.500" é meio quilo. "1.000,00" e "0,500" também valem.
const pmeNumero=(v,dinheiro=false)=>{const t=String(v??'').trim().replace(/\s|R\$/g,'');if(t.includes(','))return t.replace(/\./g,'').replace(',','.');return dinheiro&&/^\d{1,3}(\.\d{3})+$/.test(t)?t.replace(/\./g,''):t;};
const pmeVirgula=v=>String(v??'').replace('.',',');
// O que vai no PUT (o formulário na tela). Um remetente em branco nunca vira o padrão.
function pmeCorpo(m){
 const f=m.form;
 return {servico_id:Number(f.servico_id),altura:Number(pmeNumero(f.altura)),largura:Number(pmeNumero(f.largura)),comprimento:Number(pmeNumero(f.comprimento)),
  peso:pmeNumero(f.peso),valor_declarado:pmeNumero(f.valor_declarado,true),
  destinatario:f.destinatario,remetente:f.remetente,produtos:f.produtos,nf_chave:f.nf_chave,remetente_padrao:m.padrao===true&&!pmeEndVazio(f.remetente)};
}
// O formulário volta ao que o DaVinci tem gravado. Sem nenhum remetente padrão ainda, o "Guardar como remetente padrão"
// já vem marcado: é o que o aviso do DaVinci diz ("preencha aqui; fica guardado como padrão").
function pmeZerar(m){
 m.form=pmeFormDe(m.dados);m.padrao=pmeEndVazio(m.dados?.sugestao?.remetente);m.voltou=false;
 m.base=JSON.stringify(pmeCorpo(m));
}
function pmePor(m,d){m.dados=d;pmeZerar(m);}
// O que está na tela é diferente do que o DaVinci tem gravado?
const pmeMexido=m=>!!m?.form&&pmeEdita(m)&&JSON.stringify(pmeCorpo(m))!==m.base;
async function pmeLer(m){
 if(m.estado==='lendo')return;
 m.estado='lendo';m.erro='';
 try{pmePor(m,await pmePedir('GET',pmeUrl(m)));pmeVoltar(m);m.estado='ok';}
 catch(err){m.estado=err?.status===403?'sem':'erro';m.erro=err?.message||'Não foi possível abrir o envio agora.';}
 pmeDesenhar(m);
 if(m.estado==='ok')pmeLerSaldo(m);
}
// O saldo da conta do Melhor Envio, para quem compra: ao abrir o painel e depois de comprar ou cancelar (o dinheiro
// mudou). Sem resposta, a linha diz; nada do painel para por causa dele.
async function pmeLerSaldo(m){
 if(!pmePode(m).comprar||m.dados?.token===false)return;
 const s=m.saldo={estado:'lendo',valor:null};pmeMudou(m);
 try{const d=await pmePedir('GET',`${PME_ROTA}/saldo`);if(d?.saldo==null)throw new Error('formato');Object.assign(s,{estado:'ok',valor:d.saldo});}
 catch(_){Object.assign(s,{estado:'erro',valor:null});}
 if(m.saldo===s)pmeMudou(m);
}
// Uma ação do envio: o POST (antes, quando o formulário pode mudar, grava o que está na tela). A resposta é o
// formulário inteiro de novo; o erro aparece em vermelho no pé do painel e fica gravado no envio (o DaVinci guarda).
// Devolve o erro (ou null), já com a ação terminada: quem encadeia outra ação (Autorizar → carrinho) faz depois.
// salvar:true grava sempre; 'mexido', só quando a pessoa mudou algo depois de gravar (antes do Autorizar e do carrinho:
// sem isso o envio iria com o endereço de antes e o campo voltaria sozinho ao que era). Se o que mudou pede outra
// cotação, o DaVinci volta o envio para antes do frete: a ação não segue, e a frase diz o que fazer.
async function pmeFazer(m,acao,corpo,{salvar=false}={}){
 if(m.ocupado)return Object.assign(new Error('Aguarde a ação em curso.'),{code:'ocupado'});
 m.ocupado=acao;m.erro='';pmeDesenhar(m);
 let falha=null;
 try{
  if(pmeEdita(m)&&(salvar===true||salvar==='mexido'&&pmeMexido(m))){
   pmePor(m,await pmePedir('PUT',pmeUrl(m),pmeCorpo(m)));
   if(salvar==='mexido'&&!pmeAcoes(m).includes(acao))throw new Error('O que você mudou foi gravado, mas muda o frete: cote de novo antes de autorizar.');
  }
  if(acao!=='salvar')pmePor(m,await pmePedir('POST',pmeUrl(m,acao),corpo||{}));
  // Cancelado: o link do PDF era da etiqueta que não vale mais.
  if(acao==='cancelar')m.pdf='';
  if(acao==='comprar'||acao==='cancelar')pmeLerSaldo(m);
 }catch(err){
  falha=err||new Error('Não foi possível agora.');
  // A falha também fica no envio: a releitura traz o erro gravado e a etapa em que parou. O que foi digitado e não
  // chegou a ser gravado continua na tela (se o envio ainda pode mudar).
  if(falha.status&&falha.status!==422&&falha.status!==403)try{
   const d=await pmePedir('GET',pmeUrl(m)),{form,padrao}=m,mexido=pmeMexido(m);
   pmePor(m,d);if(mexido&&pmeEdita(m))Object.assign(m,{form,padrao});
  }catch(_){}
  m.erro=falha.message||'Não foi possível agora.';
 }
 m.ocupado='';pmeDesenhar(m);
 return falha;
}

// ─── Sair com algo digitado ──────────────────────────────────────────────────────────────────────
// Fechar o painel, Esc, outro pedido, outra subaba ou outra tela com algo digitado e não salvo: pergunta antes. Com uma
// ação em curso, espera ela terminar.
const pmePendente=()=>{const m=pmeAtual();return !!m&&(!!m.ocupado||pmeMexido(m));};
function pmeSair(seguir){
 const m=pmeAtual();
 if(m?.ocupado){message('Aguarde: o DaVinci ainda está respondendo sobre este envio.');return;}
 if(!pmeMexido(m)){seguir();return;}
 if(document.getElementById('pme-sair'))return;
 pmeJanela('pme-sair','Sair sem salvar?',`<p class="pr-pergunta">O que você mudou no envio do pedido ${esc(pmePedido(m))} ainda não foi salvo.</p>`,'Salvar e sair','',async()=>{
  const falha=await pmeFazer(m,'salvar',null,{salvar:true});if(falha)throw falha;
  return seguir;
 },{texto:'Sair sem salvar',ir:()=>{pmeZerar(m);seguir();}});
}
// Os cliques que tiram o painel da tela param aqui e, se a pessoa seguir, são repetidos (como no cadastro do produto).
const PME_SAIDAS='[data-pv-painel-fechar],[data-pv-resumo],[data-pv-situacoes],[data-pv-status],[data-pv-envio],[data-pv-subaba],[data-sales-view],[data-store-sale],[data-page],[data-menu-target],[data-products-view],[data-open-product],[data-open-order],#back';
document.addEventListener('click',e=>{
 if(!pmePendente())return;
 const alvo=e.target.closest?.(PME_SAIDAS);if(!alvo||alvo.disabled)return;
 e.preventDefault();e.stopImmediatePropagation();
 if(typeof closeTopMenus==='function')closeTopMenus();
 pmeSair(()=>{
  // O Salvar redesenha o painel (e a lista pode ter sido relida): o botão clicado pode já ser outro, igual, na tela.
  const igual=alvo.isConnected?alvo:document.querySelector(alvo.tagName+[...alvo.attributes].filter(a=>a.name==='id'||a.name.startsWith('data-')).map(a=>`[${a.name}="${pvSel(a.value)}"]`).join(''));
  if(igual){igual.click();return;}
  alvo.hidden=true;document.body.append(alvo);alvo.click();alvo.remove();
 });
},true);
// F5, fechar a aba ou sair do DaVinci: o aviso do navegador.
window.addEventListener('beforeunload',e=>{if(pmePendente()){e.preventDefault();e.returnValue='';}});
// O painel que fecha sem passar pela pergunta (o Voltar do navegador, um pedido aberto por outra tela do DaVinci): o que
// estava digitado fica guardado e volta quando o painel do mesmo pedido abrir, se o envio não mudou desde então.
const pmeGuardados=new Map();
function pmeFechou(p){const m=p?.me;if(pmeMexido(m))pmeGuardados.set(m.numero,{form:m.form,padrao:m.padrao,base:m.base});}
function pmeVoltar(m){
 const g=pmeGuardados.get(m.numero);if(!g)return;
 pmeGuardados.delete(m.numero);
 if(g.base===m.base&&pmeEdita(m))Object.assign(m,{form:g.form,padrao:g.padrao,voltou:true});
}

// ─── Textos ──────────────────────────────────────────────────────────────────────────────────────
const pmeReais=v=>v===null||v===undefined||v===''?pvDash:brl(v);
function pmeData(v,hora=false){
 const s=String(v||'');if(!s)return pvDash;
 const d=new Date(s);if(Number.isNaN(d.getTime()))return s;
 const o={timeZone:'America/Sao_Paulo',day:'2-digit',month:'2-digit',year:'numeric',...(hora?{hour:'2-digit',minute:'2-digit'}:{})};
 return d.toLocaleString('pt-BR',o).replace(',','');
}
const pmeAmbiente=a=>a==='sandbox'?'<span class="pme-ambiente is-sandbox" title="Ambiente de teste do Melhor Envio: nada é cobrado de verdade">Sandbox (teste)</span>':'<span class="pme-ambiente is-producao" title="Melhor Envio de verdade: comprar gasta o saldo">Produção</span>';
const pmePrazo=e=>e?.prazo_dias?`${qty(e.prazo_dias)} ${Number(e.prazo_dias)===1?'dia':'dias'}`:'';
const pmeAviso=(html,classe='',attr='')=>`<p class="pme-aviso${classe?` ${classe}`:''}"${attr?` ${attr}`:''}>${html}</p>`;
const pmeLink=(attr,texto)=>`<button type="button" class="pv-alterar" ${attr}>${esc(texto)}</button>`;

// ─── Os blocos do painel ─────────────────────────────────────────────────────────────────────────
const pmeGrupo=(chave,titulo,corpo,lado='')=>`<section class="pv-grupo" data-pme-cartao="${chave}">${lado?`<div class="pv-grupo-cabeca"><h3 class="pv-grupo-titulo">${esc(titulo)}</h3>${lado}</div>`:`<h3 class="pv-grupo-titulo">${esc(titulo)}</h3>`}${corpo}</section>`;
function pmeEtapas(e,etapas){
 const lista=Array.isArray(etapas)&&etapas.length?etapas.map(x=>[x.chave,x.nome]):PME_ETAPAS_FABRICA;
 const cancelado=e?.status==='cancelado',atual=e?lista.findIndex(([k])=>k===e.status):-1;
 return `<ol class="pme-etapas${cancelado?' is-cancelado':''}" aria-label="Etapas do envio">${lista.map(([k,nome],i)=>{
  const feito=!cancelado&&atual>=0&&i<=atual,agora=!cancelado&&i===atual;
  const erro=!cancelado&&e?.erro&&i===atual+1;
  return `<li class="pme-etapa${feito?' is-feita':''}${agora?' is-atual':''}${erro?' is-erro':''}" data-pme-etapa="${k}"${agora?' aria-current="step"':''}><span class="pme-etapa-bola">${feito?'✓':i+1}</span><span class="pme-etapa-nome">${esc(nome)}</span></li>`;
 }).join('')}</ol>${cancelado?pmeAviso(`Envio cancelado${e.cancelado_por?` por ${esc(e.cancelado_por)}`:''} em ${esc(pmeData(e.cancelado_em,true))}. Salve o formulário para começar outro.`,'is-erro'):''}`;
}
// A largura (de 12) vai em classe (pme-l2 … pme-l12, bling-layout.css): a tela do ERP não aceita style="" no HTML (CSP style-src
// 'self', erp_local/api.py), e sem ela os campos saem espremidos.
function pmeCampo(m,rotulo,chave,valor,largura,{decimal=false,dica='',max=150,lista=null}={}){
 const off=pmeTravado(m)?' disabled':'',foco=`data-pme-campo="${chave}" data-pv-focus="pme.${chave}"`;
 const campo=lista?`<select ${foco}${off}>${lista.map(([v,t])=>`<option value="${esc(v)}" ${String(v)===String(valor)?'selected':''}>${esc(t)}</option>`).join('')}</select>`
  :`<input ${foco} type="text" value="${esc(valor)}" maxlength="${max}" autocomplete="off"${decimal?' inputmode="decimal"':''}${off}>`;
 return `<label class="pme-campo pme-l${largura}"><span>${esc(rotulo)}</span>${campo}${dica?`<small>${esc(dica)}</small>`:''}</label>`;
}
// Os textos e links que dependem do que está digitado: trocados no lugar e só quando mudam (pmeMudou), sem redesenhar o
// painel nem tirar o link de baixo do clique da pessoa.
const PME_LUGARES={
 padrao:m=>{const n=k=>Number(pmeNumero(m.form[k],k==='valor_declarado')),p=k=>Number(pmeNumero(PME_PADRAO[k],k==='valor_declarado'));return !pmeTravado(m)&&Object.keys(PME_PADRAO).some(k=>n(k)!==p(k))?pmeLink('data-pme-padrao','Voltar ao padrão (SEDEX, 15×15×15, 0,500 kg, R$ 1.000)'):'';},
 remetente:m=>{const r=m.dados?.sugestao?.remetente;return !pmeTravado(m)&&!pmeEndVazio(r)&&JSON.stringify(pmeRemDe(r))!==JSON.stringify(m.form.remetente)?pmeLink('data-pme-usar-padrao','Preencher com o remetente padrão'):'';},
 resumo:m=>pmeResumo(m),
 saldo:m=>pmeSaldo(m),
};
const pmeLugar=(m,nome,tag='p',classe='pme-nota')=>`<${tag} class="${classe}" data-pme-lugar="${nome}">${PME_LUGARES[nome](m)}</${tag}>`;
function pmeMudou(m){
 if(pmeNaTela(m))for(const el of document.querySelectorAll('#pv-painel [data-pme-lugar]')){const html=PME_LUGARES[el.dataset.pmeLugar](m);if(el.pmeHtml!==html){el.pmeHtml=html;el.innerHTML=html;}}
}
function pmePacote(m){
 const f=m.form;
 return pmeGrupo('pacote','Pacote',`<div class="pme-campos">${pmeCampo(m,'Serviço','servico_id',f.servico_id,6,{lista:PME_SERVICOS})}${pmeCampo(m,'Valor declarado (R$)','valor_declarado',f.valor_declarado,6,{decimal:true,max:12})}${PME_CAIXA.map(([k,r])=>pmeCampo(m,r,k,f[k],3,{decimal:true,max:12})).join('')}</div>${pmeLugar(m,'padrao')}`);
}
function pmeEndereco(m,qual){
 const f=m.form[qual],rem=qual==='remetente';
 const campos=(rem?PME_REMETENTE:PME_ENDERECO).map(([k,r])=>pmeCampo(m,r,`${qual}.${k}`,f[k],rem&&k==='email'?12:PME_LARGURA[k],{max:k==='state_abbr'?2:150})).join('');
 if(!rem)return pmeGrupo(qual,'Destinatário',`<div class="pme-campos">${campos}</div>`);
 const guardar=pmeEdita(m)?`<label class="pme-marca"><input type="checkbox" data-pme-guardar data-pv-focus="pme.guardar" ${m.padrao?'checked':''}${m.ocupado?' disabled':''}>Guardar como remetente padrão</label>`:'';
 return pmeGrupo(qual,'Remetente',`<div class="pme-campos">${campos}</div>${guardar}${pmeLugar(m,'remetente')}`,`<button type="button" class="pv-alterar" data-pme-remetente title="O remetente que entra nos envios novos">${pmePode(m).editar?'Ver ou mudar o remetente padrão':'Ver o remetente padrão'}</button>`);
}
// A nota é só informação: o envio vai ao Melhor Envio como o do Bling, sem ela.
function pmeNota(m){
 const s=m.dados?.sugestao||{},chave=m.form.nf_chave;
 const qual=s.nf_numero||s.nf_emitente?`NF ${esc(s.nf_numero||'')}${s.nf_emitente?` · ${esc(s.nf_emitente)}`:''}`:'';
 const linhas=[qual&&`${qual}${s.nf_pelo_documento?' · achada pelo CPF/CNPJ do cliente: pode ser de outra compra dele':''}`,chave&&`Chave ${esc(chave)}`].filter(Boolean);
 return pmeGrupo('nota','Nota fiscal',(linhas.length?linhas:['Nenhuma nota achada para este pedido. A etiqueta não depende dela.']).map(t=>`<p class="pme-nota">${t}</p>`).join(''));
}
function pmeProdutos(m){
 const lista=m.form.produtos;
 const linhas=lista.length?lista.map(p=>`<tr><td>${esc(p.name)}</td><td class="pme-num">${qty(p.quantity)}</td><td class="pme-num">${esc(pmeReais(p.unitary_value))}</td></tr>`).join(''):'<tr><td colspan="3">Sem produtos no pedido.</td></tr>';
 return pmeGrupo('produtos','Produtos',`<table class="pme-mini"><thead><tr><th>Produto</th><th class="pme-num">Qtd.</th><th class="pme-num">Valor</th></tr></thead><tbody>${linhas}</tbody></table>`);
}
function pmeFrete(m){
 const e=m.dados?.envio,s=m.dados?.sugestao||{};
 const projetado=e?.frete_projetado??s.frete_projetado;
 const acima=e?.frete_cotado&&projetado&&Number(e.frete_cotado)>Number(projetado);
 const quem=(quando,nome)=>`${esc(pmeData(quando,true))}${nome?` · ${esc(nome)}`:''}`;
 return pmeGrupo('frete','Frete e etiqueta',[
  pvCampo('Frete cotado',e?.frete_cotado?`<strong>${esc(pmeReais(e.frete_cotado))}</strong>${pmePrazo(e)?` · ${esc(pmePrazo(e))}`:''}`:'ainda não cotado'),
  pvCampo('Frete projetado',projetado?`${esc(pmeReais(projetado))} <span class="pv-cinza">(lançado no pedido)</span>`:'o pedido está sem frete lançado'),
  acima?pmeAviso(`O frete passou do projetado em ${esc(pmeReais(Number(e.frete_cotado)-Number(projetado)))}.`):'',
  e?.autorizado_em?pvCampo('Autorizado',quem(e.autorizado_em,e.autorizado_por))+(e.autorizacao_texto?`<p class="pme-nota">${esc(e.autorizacao_texto)}</p>`:''):'',
  e?.me_protocolo?pvCampo('No Melhor Envio',esc(e.me_protocolo)):'',
  e?.me_preco?pvCampo('Valor da etiqueta',`<strong>${esc(pmeReais(e.me_preco))}</strong>`):'',
  e?.comprado_em?pvCampo('Comprada',quem(e.comprado_em,e.comprado_por)):'',
  pmeEtiquetaLinhas(m),
  e?.rastreio?pvCampo('Rastreio',`<span class="pv-mono">${esc(e.rastreio)}</span>${pvCopiarBotao(e.rastreio,'o rastreio')}`):'',
  pmeAmazonLinhas(m),
 ].join(''));
}
// 14/12/2026: a etiqueta guardada no DaVinci sai junto com a DANFE simplificada do Bling 104 (a mesma junção do
// Controle de Estoque); sem ela guardada, o link do Melhor Envio.
const pmeEtiquetaDaVinci=m=>m.dados?.etiqueta_davinci?.guardada?pmeUrl(m,'etiqueta'):'';
function pmeEtiquetaLinhas(m){
 const e=m.dados?.envio;
 // Pedido Cancelado ou em Aguardando cancelamento: nem o link do DaVinci, nem o do Melhor Envio (o aviso do alto diz).
 if(m.dados?.pedido?.preso)return e?.impresso_em||e?.gerado_em?pvCampo('Etiqueta','não pode ser impressa'):'';
 const g=m.dados?.etiqueta_davinci||{},nossa=pmeEtiquetaDaVinci(m);
 const abrir=(url,texto)=>pvCampo('Etiqueta',`<a href="${esc(url)}" target="_blank" rel="noopener" data-pme-pdf>${texto}</a>`);
 if(nossa)return abrir(nossa,g.danfe?'Abrir etiqueta + DANFE':'Abrir etiqueta')+(g.danfe?'<p class="pme-nota">Sai junto com a DANFE simplificada do Bling 104.</p>':pmeAviso('A DANFE simplificada ainda não chegou ao DaVinci: por enquanto sai só a etiqueta.'));
 const url=m.pdf||e?.etiqueta_url;
 if(!url)return '';
 return abrir(url,'Abrir o PDF')+(e?.impresso_em?pmeAviso('A etiqueta não ficou guardada no DaVinci: abra pelo Melhor Envio e imprima a DANFE simplificada à parte.'):'');
}
// O aviso à Amazon de que o pedido saiu (Correios, SEDEX e o rastreio): o DaVinci faz sozinho quando o rastreio chega.
function pmeAmazonLinhas(m){
 const a=m.dados?.amazon;
 if(!a)return '';
 if(a.avisado_em)return pvCampo('Amazon',`avisada em ${esc(pmeData(a.avisado_em,true))}`)+(a.aviso?`<p class="pme-nota">${esc(a.aviso)}</p>`:'');
 return a.aviso?pmeAviso(`Amazon não avisada: ${esc(a.aviso)}`,'','data-pme-amazon'):'';
}
function pmeHistorico(m){
 const h=(m.dados?.envio?.historico||[]).slice().reverse();
 return h.length?pmeGrupo('historico','Histórico',`<ul class="pme-historico">${h.map(x=>`<li><span>${esc(pmeData(x.quando,true))}</span><strong>${esc(x.etapa)}</strong><span>${esc(x.quem||'')}</span>${x.detalhe?`<small>${esc(x.detalhe)}</small>`:''}</li>`).join('')}</ul>`):'';
}
// A parte do Melhor Envio no corpo do painel (pvEnvioHtml). Sem a permissão no DaVinci (403), nada: o painel de sempre.
function pmeSecao(m){
 if(m.estado==='sem')return '';
 const d=m.dados,e=d?.envio;
 const topo=corpo=>`<section class="pv-grupo pme-inicio" data-pme="${esc(m.numero)}"><div class="pv-grupo-cabeca"><h3 class="pv-grupo-titulo">Etiqueta do Melhor Envio</h3>${d?pmeAmbiente(e?.ambiente||d.ambiente):''}</div>${corpo}</section>`;
 if(!d||!m.form)return topo(m.estado==='erro'?`<p class="lst-erro" role="alert">${esc(m.erro)} <button type="button" class="lst-link" data-pme-reler>Tentar de novo</button></p>`:pvNota('Carregando o envio…'));
 const p=d.pedido||{},falha=m.erro||e?.erro||'';
 return topo([
  d.token===false?pmeAviso('Falta o token do Melhor Envio no DaVinci. Sem ele nada é cotado nem comprado (o administrador cola o token em Conciliação › Amazon › Melhor Envio).','is-erro','role="alert"'):'',
  pmeEtapas(e,d.etapas),
  m.voltou?pmeAviso(`Voltou o que você tinha digitado e não salvou. ${pmeLink('data-pme-descartar','Descartar')}`,'','data-pme-voltou'):'',
  p.envio_modo&&p.envio_modo!=='proprio'?pmeAviso(`Este pedido não é de envio próprio (${esc(p.envio_nome||p.envio_modo)}): confira antes de comprar a etiqueta.`):'',
  p.rastreio_logistica&&!e?.rastreio?pmeAviso(`A Logística já tem um rastreio deste pedido (${esc(p.rastreio_logistica)}).`):'',
  // O aviso que repete a falha (no pé do painel) não sai de novo aqui.
  ...(d.sugestao?.avisos||[]).filter(t=>t&&t!==falha).map(t=>pmeAviso(esc(t))),
 ].join(''))+pmePacote(m)+pmeFrete(m)+pmeEndereco(m,'destinatario')+pmeEndereco(m,'remetente')+pmeNota(m)+pmeProdutos(m)+pmeHistorico(m);
}

// ─── O pé do painel: a falha, a etapa e os botões, sempre à vista ────────────────────────────────
function pmeResumo(m){
 const e=m.dados?.envio,preco=e?.me_preco||e?.frete_cotado;
 const partes=[`<strong>${esc(e?e.status_nome||'':'Ainda não salvo')}</strong>`,preco?`frete ${esc(pmeReais(preco))}${pmePrazo(e)?` (${esc(pmePrazo(e))})`:''}`:'',e?.rastreio?esc(e.rastreio):''].filter(Boolean).join(' · ');
 return partes+(pmeMexido(m)?' <span class="pme-nao-salvo">mudanças não salvas</span>':'');
}
// O saldo da conta, ao lado dos botões; em vermelho quando não paga a etiqueta que está por comprar.
const pmeFalta=m=>{const e=m.dados?.envio,v=m.saldo?.valor,p=e?.valor_a_pagar;return v!=null&&p&&!e.comprado_em&&Number(v)<Number(p)?Number(p)-Number(v):0;};
function pmeSaldo(m){
 const s=m.saldo;if(!s)return '';
 if(s.valor==null)return s.estado==='erro'?`Saldo no Melhor Envio: não foi possível ler agora. ${pmeLink('data-pme-saldo-reler','Tentar de novo')}`:'Saldo no Melhor Envio: lendo…';
 const falta=pmeFalta(m);
 return `Saldo no Melhor Envio: <strong>${esc(pmeReais(s.valor))}</strong>${falta?` <span class="pme-falta">faltam ${esc(pmeReais(falta))} para esta etiqueta</span>`:''}`;
}
// Os botões: só os da etapa (`acoes` da resposta) que a pessoa pode (`pode`).
function pmeBotoes(m){
 const a=new Set(pmeAcoes(m)),p=pmePode(m),e=m.dados?.envio,off=m.ocupado?' disabled':'';
 const b=(acao,texto,classe='is-primario',dica='')=>`<button type="button" class="pv-botao${classe?` ${classe}`:''}" data-pme-acao="${acao}" data-pv-focus="pme.acao.${acao}"${dica?` title="${esc(dica)}"`:''}${off}>${m.ocupado===acao?'Aguarde…':esc(texto)}</button>`;
 const lista=[];
 if(p.editar){
  if(a.has('salvar'))lista.push(b('salvar','Salvar',''));
  if(a.has('cotar'))lista.push(b('cotar',e?.frete_cotado?'Cotar de novo':'Cotar frete',a.has('autorizar')?'':'is-primario','Grava o formulário e pergunta o frete ao Melhor Envio'));
  if(a.has('autorizar'))lista.push(b('autorizar','Autorizar','is-primario','Confere o frete com o projetado e põe o envio no carrinho do Melhor Envio (ainda não gasta)'));
  if(a.has('carrinho'))lista.push(b('carrinho','Pôr no carrinho','is-primario','Leva o envio ao carrinho do Melhor Envio (ainda não gasta)'));
 }
 if(a.has('comprar'))lista.push(p.comprar?b('comprar',`Comprar etiqueta${e?.valor_a_pagar?` (${pmeReais(e.valor_a_pagar)})`:''}`,'pme-comprar','Compra a etiqueta: gasta o saldo do Melhor Envio'):'<span class="pme-nota">Comprar a etiqueta é de quem tem a permissão "comprar" (Cadastros › Usuários grupos).</span>');
 if(p.editar){
  if(a.has('gerar'))lista.push(b('gerar','Gerar etiqueta'));
  if(a.has('imprimir'))lista.push(b('imprimir',e?.impresso_em?'Imprimir de novo':'Imprimir etiqueta'));
  if(a.has('rastreio')&&!e?.rastreio)lista.push(b('rastreio','Buscar rastreio',''));
  if(m.dados?.amazon?.pode_avisar)lista.push(b('avisar-amazon','Avisar a Amazon','','Confirma na Amazon que o pedido saiu: Correios, SEDEX e o rastreio'));
 }
 if(p.excluir&&a.has('cancelar'))lista.push(b('cancelar','Cancelar envio','pme-perigo'));
 if(!p.editar&&!lista.length)lista.push('<span class="pme-nota">Só consulta: sem a permissão Editar de Envios Melhor Envio.</span>');
 return `<div class="pme-botoes" data-pme-botoes>${lista.join('')}</div>`;
}
function pmePe(m){
 if(m.estado==='sem'||!m.dados||!m.form)return '';
 const falha=m.erro||m.dados.envio?.erro||'';
 return `<div class="pv-painel-pe" data-pme-pe>${falha?pmeAviso(esc(falha),'is-erro','role="alert" data-pme-erro'):''}${pmeLugar(m,'resumo','p','pme-resumo')}${pmeLugar(m,'saldo','p','pme-resumo pme-saldo')}${pmeBotoes(m)}</div>`;
}

// ─── Janelas (Comprar, Autorizar acima, Cancelar, Sair sem salvar, Remetente padrão) ─────────────
// `outro` = um segundo caminho ({texto, ir}) entre o Voltar e o botão principal. O que `ir` devolver (uma função) corre
// depois que a janela fechou.
function pmeJanela(id,titulo,corpo,botao,classe,ir,outro=null){
 const d=openProductDialog(id,titulo,`<button type="button" class="pm-fin-x" data-pme-fechar aria-label="Fechar" title="Fechar">×</button><div class="pr-corpo pme-corpo">${corpo}</div><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-pme-fechar>Voltar</button>${outro?`<button type="button" class="secondary" data-pme-outro>${esc(outro.texto)}</button>`:''}<button type="button" class="${classe}" data-pme-ir>${esc(botao)}</button></div>`);
 d.classList.add('pm-fin-dialog','pr-dialog','pme-dialog');
 const fechar=()=>{if(d.dataset.busy==='1')return;if(d.isConnected){actionKeysDrop(d.dataset.idemScope);d.remove();}};
 d.addEventListener('click',async e=>{
  if(e.target.closest('[data-pme-fechar]')){fechar();return;}
  if(d.dataset.busy==='1')return;
  if(e.target.closest('[data-pme-outro]')){fechar();outro.ir();return;}
  if(!e.target.closest('[data-pme-ir]'))return;
  const erro=d.querySelector('.p2-dialog-error');erro.hidden=true;
  d.dataset.busy='1';d.querySelectorAll('button').forEach(x=>{x.disabled=true;});
  try{const depois=await ir(d);d.dataset.busy='';fechar();if(typeof depois==='function')depois();}
  catch(err){d.dataset.busy='';d.querySelectorAll('button').forEach(x=>{x.disabled=false;});erro.textContent=err?.message||'Não foi possível agora.';erro.hidden=false;}
 });
 d.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();fechar();}});
 return d;
}
// A ação feita de dentro da janela: o erro volta para a janela (ela fica aberta).
async function pmeFazerJanela(m,acao,corpo){const falha=await pmeFazer(m,acao,corpo);if(falha)throw falha;}
// Comprar: a janela diz o pedido, o valor e que gasta o saldo; o valor vai junto (o DaVinci recusa se o preço mudou).
function pmeComprarAbrir(m){
 const e=m.dados?.envio,valor=e?.valor_a_pagar;if(!e||!valor)return;
 const teste=e.ambiente==='sandbox';
 // Já tem rastreio na Logística ou uma etiqueta guardada que não é deste envio: comprar seria pagar a segunda.
 const p=m.dados?.pedido||{},outra=p.rastreio_logistica?`a Logística já tem o rastreio ${p.rastreio_logistica}`:m.dados?.etiqueta_davinci?.guardada&&!e.etiqueta_guardada_em?'já existe uma etiqueta guardada no DaVinci':'';
 const fora=p.envio_modo&&p.envio_modo!=='proprio'?p.envio_nome||p.envio_modo:'';
 const dobro=outra||fora?pmeAviso(outra?`Atenção: ${esc(outra)} para este pedido. Comprar agora paga uma SEGUNDA etiqueta.`:`Atenção: este pedido não é de envio próprio (${esc(fora)}).`,'is-erro','role="alert" data-pme-dobro'):'';
 // O saldo lido ao abrir o painel (o Melhor Envio confere o de verdade ao pagar).
 const tem=m.saldo?.valor,falta=pmeFalta(m);
 const saldo=tem==null?'':falta?pmeAviso(`O saldo é ${esc(pmeReais(tem))}: faltam ${esc(pmeReais(falta))}. Ponha saldo na conta do Melhor Envio antes de comprar.`,'is-erro','role="alert" data-pme-sem-saldo'):`<p class="pme-nota" data-pme-saldo-compra>Saldo agora: ${esc(pmeReais(tem))}. Depois da compra: ${esc(pmeReais(Number(tem)-Number(valor)))}.</p>`;
 // O DaVinci confere de novo na hora de pagar: sem o aviso acima, ele recusa e diz o porquê; o clique seguinte é de quem leu.
 let avisado=!!dobro;
 const corpo=`<p class="pr-pergunta">Comprar a etiqueta ${esc(e.servico_nome||'SEDEX')} do pedido ${esc(pmePedido(m))} por <strong>${esc(pmeReais(valor))}</strong>?</p>${dobro}<p class="pme-nota">${teste?'Ambiente de TESTE (sandbox): o saldo é de mentira, nada é cobrado.':'Isto GASTA o saldo do Melhor Envio. Cancelar depois só devolve o dinheiro se for feito em até 12 horas e antes da postagem.'}</p>${saldo}<p class="pme-nota">Para: ${esc(e.destinatario?.name||'')} · ${esc([e.destinatario?.city,e.destinatario?.state_abbr].filter(Boolean).join(' / '))}</p>`;
 pmeJanela('pme-comprar','Comprar etiqueta',corpo,`Comprar por ${pmeReais(valor)}`,'',async()=>{
  try{await pmeFazerJanela(m,'comprar',avisado?{valor,mesmo_assim:true}:{valor});}
  catch(err){if(err?.code==='ja_tem_etiqueta')avisado=true;throw err;}
 });
}
function pmeAcimaAbrir(m,texto){
 const e=m.dados?.envio;
 const corpo=`<p class="pr-pergunta">${esc(texto)}</p><p class="pme-nota">Frete cotado ${esc(pmeReais(e?.frete_cotado))} · projetado ${esc(pmeReais(e?.frete_projetado))}. Autorizar mesmo assim (fica gravado que foi você)?</p>`;
 pmeJanela('pme-acima','Autorizar acima do projetado',corpo,'Autorizar mesmo assim','',async()=>{
  await pmeFazerJanela(m,'autorizar',{forcar:true});
  return ()=>pmeCarrinhoDepois(m);
 });
}
// Autorizado: o envio vai direto ao carrinho do Melhor Envio (não gasta nada; traz o preço final da etiqueta). Se o
// painel já não é o dele, para aí: ao abrir de novo, o "Pôr no carrinho" está lá.
function pmeCarrinhoDepois(m){if(pmeNaTela(m)&&pmeAcoes(m).includes('carrinho'))pmeFazer(m,'carrinho');}
function pmeCancelarAbrir(m){
 const e=m.dados?.envio;if(!e)return;
 const pago=['comprado','etiqueta_gerada','impressa','postado'].includes(e.status);
 // A Amazon já soube deste rastreio: a etiqueta nova não troca sozinha o que ela mostra ao cliente.
 const amazon=m.dados?.amazon?.avisado_em?pmeAviso('A Amazon já foi avisada com este rastreio: se fizer outra etiqueta, troque o rastreio na Seller Central.'):'';
 const corpo=`<p class="pr-pergunta">Cancelar o envio do pedido ${esc(pmePedido(m))}?</p><p class="pme-nota">${pago?'A etiqueta já foi comprada: o Melhor Envio só devolve o valor se o cancelamento for em até 12 horas e antes da postagem.':e.status==='no_carrinho'?(e.erro_etapa==='comprar'?'A última tentativa de comprar deu erro: o DaVinci pergunta antes ao Melhor Envio se ela foi paga e só cancela se não foi.':'O envio sai do carrinho do Melhor Envio (nada foi pago).'):'Nada foi enviado ao Melhor Envio ainda.'}</p>${amazon}<label class="pr-campo"><span>Motivo</span><input data-pme-motivo maxlength="200" autocomplete="off" placeholder="ex.: cliente cancelou"></label>`;
 pmeJanela('pme-cancelar','Cancelar envio',corpo,'Cancelar o envio','danger',d=>pmeFazerJanela(m,'cancelar',{motivo:String(d.querySelector('[data-pme-motivo]')?.value||'').trim()}));
}
// O remetente padrão (o que entra nos envios novos de todas as contas): ver e, com "editar", mudar. Gravado, entra
// também neste envio se o Remetente dele está em branco (falta salvar, como qualquer campo). "Usar o mesmo do Bling"
// preenche a janela com o remetente do último envio que o Bling criou no Melhor Envio: quem confere e grava é a pessoa.
async function pmeRemetenteAbrir(m){
 let atual;
 try{atual=await pmePedir('GET',`${PME_ROTA}/remetente`);}catch(err){message(err?.message||'Não foi possível ler o remetente.',true);return;}
 if(!pmeNaTela(m))return;
 const dados=pmeRemDe(atual?.dados),edita=pmePode(m).editar===true;
 const campos=PME_REMETENTE.map(([k,r])=>`<label class="pr-campo"><span>${esc(r)}</span><input data-pme-rem="${k}" value="${esc(dados[k]||'')}" maxlength="${k==='state_abbr'?2:150}" autocomplete="off"${edita?'':' disabled'}></label>`).join('');
 const faltas=lista=>(lista||[]).length?pmeAviso(`Falta: ${esc(lista.map(t=>String(t).replace(/^Remetente: /,'')).join(', '))}`):'';
 const bling=edita?'<p class="pme-rem-bling"><button type="button" class="secondary" data-pme-rem-bling title="Preenche com o remetente do último envio que o Bling criou no Melhor Envio">Usar o mesmo do Bling</button><span class="pme-nota" data-pme-rem-origem role="status"></span></p>':'';
 const quem=atual?.atualizado_por?`<p class="pme-nota">Gravado por ${esc(atual.atualizado_por)} em ${esc(pmeData(atual.atualizado_em,true))}.</p>`:'';
 const d=pmeJanela('pme-remetente','Remetente padrão',`${bling}<div data-pme-rem-faltas>${faltas(atual?.faltas)}</div><div class="pme-rem-campos">${campos}</div>${quem}`,'Gravar','',async d2=>{
  const novo=Object.fromEntries(PME_ENDERECO.map(([k])=>[k,String(d2.querySelector(`[data-pme-rem="${k}"]`)?.value||'').trim()]));
  const r=await pmePedir('PUT',`${PME_ROTA}/remetente`,{dados:novo});
  const gravado=pmeRemDe(r?.dados||novo),entra=!pmeTravado(m)&&pmeEndVazio(m.form.remetente)&&!pmeEndVazio(gravado);
  if(m.dados?.sugestao)m.dados.sugestao.remetente=gravado;
  if(entra)m.form.remetente={...gravado};
  // Já há um padrão: o "Guardar como remetente padrão", que veio marcado por não haver nenhum, volta a ser escolha.
  if(!pmeEndVazio(gravado))m.padrao=false;
  pmeDesenhar(m);
  message(entra?'Remetente padrão gravado e posto neste envio. Falta salvar o envio.':'Remetente padrão gravado.');
 });
 if(!edita){d.querySelector('[data-pme-ir]')?.remove();return;}
 d.querySelector('[data-pme-rem-bling]').addEventListener('click',async e=>{
  const b=e.currentTarget,origem=d.querySelector('[data-pme-rem-origem]'),erro=d.querySelector('.p2-dialog-error');
  // Enquanto lê, nada de digitar nem gravar; fechar, sim (a resposta que chega depois não faz nada).
  const espera=v=>{d.querySelectorAll('input,[data-pme-ir],[data-pme-rem-bling]').forEach(x=>{x.disabled=v;});b.textContent=v?'Lendo…':'Usar o mesmo do Bling';};
  erro.hidden=true;origem.textContent='';espera(true);
  try{
   const r=await pmePedir('GET',`${PME_ROTA}/remetente/bling`),rem=pmeRemDe(r?.dados);
   for(const [k] of PME_REMETENTE)d.querySelector(`[data-pme-rem="${k}"]`).value=rem[k];
   d.querySelector('[data-pme-rem-faltas]').innerHTML=faltas(r?.faltas);
   origem.textContent=`Veio do envio${r?.pedido?` do pedido ${r.pedido}`:''}${r?.criado_em?`, de ${pmeData(r.criado_em)}`:''}. Confira e clique em Gravar.`;
  }catch(err){erro.textContent=err?.message||'Não foi possível ler o remetente do Bling agora.';erro.hidden=false;}
  espera(false);
 });
}

// Depois do Imprimir: o DaVinci guardou a etiqueta e passou o pedido para Em digitação, e ele já aparece para o pessoal
// imprimir (Controle de Estoque e a coluna Imprimir daqui). Não passou: a frase diz por quê.
function pmePessoal(m){
 const x=m.dados?.pessoal;if(!x)return;
 if(x.aviso){message(x.aviso,true);return;}
 if(pmeNaTela(m)){pvSituacaoDeAgora(pvPainel,{id:21,nome:'Em digitação'});pmeDesenhar(m);}
 if(typeof pvExpReler==='function')pvExpReler(0);
 if(x.mudou)message(`Pedido ${pmePedido(m)} passou para Em digitação: a etiqueta já aparece para o pessoal imprimir.`);
}

// ─── Cliques e campos ────────────────────────────────────────────────────────────────────────────
async function pmeAcao(m,acao){
 if(acao==='salvar'){if(!await pmeFazer(m,'salvar',null,{salvar:true}))message('Envio salvo.');return;}
 if(acao==='cotar'){await pmeFazer(m,'cotar',{},{salvar:true});return;}
 if(acao==='autorizar'){
  const err=await pmeFazer(m,'autorizar',{forcar:false},{salvar:'mexido'});
  if(!err){pmeCarrinhoDepois(m);return;}
  // Acima do projetado (ou sem ele): o administrador autoriza na janela; os outros ficam com o aviso.
  if(['acima_do_projetado','sem_projetado'].includes(err.code)&&pmePode(m).autorizar_acima&&pmeNaTela(m))pmeAcimaAbrir(m,err.message);
  return;
 }
 if(acao==='comprar'){pmeComprarAbrir(m);return;}
 if(acao==='cancelar'){pmeCancelarAbrir(m);return;}
 if(acao==='imprimir'){
  if(await pmeFazer(m,'imprimir',{}))return;
  pmePessoal(m);
  if(!pmeNaTela(m))return;
  const url=pmeEtiquetaDaVinci(m)||m.dados?.envio?.etiqueta_url;
  if(url&&(/^https:\/\//.test(url)||url.startsWith(PME_ROTA))){m.pdf=url;pmeDesenhar(m);try{window.open(url,'_blank','noopener');}catch(_){}}
  return;
 }
 await pmeFazer(m,acao,{},{salvar:'mexido'});
}
document.addEventListener('click',e=>{
 const m=pmeAtual(),t=e.target;if(!m||!t.closest?.('#pv-painel'))return;
 if(t.closest('[data-pme-saldo-reler]')){pmeLerSaldo(m);return;}
 if(t.closest('[data-pme-reler]')){pmeLer(m);pmeDesenhar(m);return;}
 if(t.closest('[data-pme-remetente]')){pmeRemetenteAbrir(m);return;}
 if(!m.form||m.ocupado)return;
 if(t.closest('[data-pme-padrao]')){Object.assign(m.form,PME_PADRAO);pmeDesenhar(m);return;}
 if(t.closest('[data-pme-usar-padrao]')){m.form.remetente=pmeRemDe(m.dados?.sugestao?.remetente);pmeDesenhar(m);return;}
 if(t.closest('[data-pme-descartar]')){pmeZerar(m);pmeDesenhar(m);return;}
 const acao=t.closest('[data-pme-acao]');
 if(acao&&!acao.disabled)pmeAcao(m,acao.dataset.pmeAcao);
});
// Digitar só guarda no estado e troca os textos que dependem disso; nada de redesenhar (o redesenho entre o apertar e o
// soltar do mouse engoliria o clique num botão logo depois de digitar).
for(const evento of ['input','change'])document.addEventListener(evento,e=>{
 const m=pmeAtual(),t=e.target;if(!m?.form||m.ocupado||!t.closest?.('#pv-painel'))return;
 if(t.matches('[data-pme-guardar]')){m.padrao=t.checked;pmeMudou(m);return;}
 if(!t.matches('[data-pme-campo]'))return;
 const [a,b]=t.dataset.pmeCampo.split('.');
 if(b)m.form[a][b]=t.value;else m.form[a]=a==='servico_id'?Number(t.value):t.value;
 pmeMudou(m);
});
