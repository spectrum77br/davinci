'use strict';
let editingProduct='',productEditTab='shipping';
// The screen state brings products light (only what lists read); the editor asks for the whole
// product when it opens and keeps it a minute, so the per-minute refresh does not reload it.
const fullProducts={};let fullProductLoading='';
function ensureFullProduct(sku){
 const index=state.products.findIndex(p=>p.sku===sku);
 if(index<0||!state.products[index].light)return true;
 const kept=fullProducts[sku];
 // M-366 (03/12/2026): a cópia guardada fica com o saldo do estado, que é o mais novo.
 if(kept&&Date.now()-kept.at<60000){kept.data.balances=state.products[index].balances;state.products[index]=kept.data;return true;}
 if(fullProductLoading!==sku){
  fullProductLoading=sku;
  fetch('/api/erp-local/products/'+encodeURIComponent(sku)+'/full').then(r=>r.ok?r.json():Promise.reject(new Error('leitura')))
   .then(full=>{if(!full||full.sku!==sku)return;fullProducts[sku]={at:Date.now(),data:full};const at=state.products.findIndex(p=>p.sku===sku);if(at>=0)state.products[at]=full;})
   .catch(()=>message('Não consegui abrir o produto agora. Tente de novo.',true))
   .finally(()=>{fullProductLoading='';if(editingProduct===sku)render();});
 }
 return false;
}
function productStructureOf(product){return product.structure||{version:0,mode:product.kind==='kit'?'virtual':'physical',components:product.components||[],expanded:product.components||[],history:[]};}
function structureSignature(parts){return JSON.stringify(parts.map(p=>({sku:p.sku,quantity:String(Number(p.quantity))})).sort((a,b)=>a.sku.localeCompare(b.sku)));}
// M-111 (27/11/2026): a aba Estrutura só no produto composto (kind kit) e como a do Bling: o Tipo de
// estoque (caixa de menu sem seta, só informa) e a tabela das peças — nº | Componente | Código (SKU) |
// Qtde | Estoque | Preço custo | Preço custo total | lixeira —, com a linha "Produto composto" no fim
// e "+ Adicionar outro item" embaixo. Contas só na tela: Estoque da peça = o da coluna Estoque da
// lista (productAvailable); Preço custo = cost_price da peça; total = Qtde × custo; estoque do kit =
// o menor (estoque da peça ÷ Qtde), para baixo; sem custo ou sem estoque conta 0. Gravar segue a
// regra de hoje (product.update com structure {version, components, reason}); o motivo, que o
// servidor exige, é pedido numa janela ao salvar. A composição de qualquer produto continua guardada.
const p2Num=n=>(Number.isFinite(n)?n:0).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
// "1.234,5" → "1234.5"; sem vírgula, o ponto é a casa decimal ("2.5"). Vazio → "".
const p2Decimal=text=>{const t=String(text??'').trim().replace(/\s/g,'').replace(/^R\$/i,'');return t.includes(',')?t.replace(/\./g,'').replace(',','.'):t;};
// Peças na ordem dos códigos do kit (separados por "+"); as que não estão nele, depois, por código.
function p2StructureOrder(kitSku,components){
 const codes=String(kitSku||'').toLowerCase().split('+').map(s=>s.trim());
 const at=c=>{const i=codes.indexOf(String(c.sku).toLowerCase());return i<0?codes.length:i;};
 return [...components].sort((a,b)=>at(a)-at(b)||(at(a)===codes.length?String(a.sku).localeCompare(String(b.sku)):0));
}
function p2PartFigures(sku,quantity){
 const part=state.products.find(p=>p.sku===sku),q=Number(p2Decimal(quantity)),ok=Number.isFinite(q)&&q>0;
 const stock=Number((part&&productAvailable(part))??0)||0,cost=Number(part?.cost_price??0)||0;
 return {part,stock,cost,q:Number.isFinite(q)?q:0,total:ok?q*cost:0,cap:ok?Math.floor(stock/q+1e-9):0};
}
// A quantidade da linha: a carregada (com todas as casas) enquanto ninguém mexe no campo.
function p2RowQuantity(row){const input=row.querySelector('[name=quantity]');return input.value.trim()===input.defaultValue.trim()?row.dataset.quantidade:p2Decimal(input.value);}
const p2StructureMeasure=value=>Number.isFinite(Number(value))&&Number(value)>0?Number(value).toLocaleString('pt-BR',{maximumFractionDigits:3,useGrouping:false}):'—';
function p2StructureDimensions(product){
 const d=product?.details||{},values=['length_cm','width_cm','height_cm'].map(k=>p2StructureMeasure(d[k]));
 return values.includes('—')?'—':values.join(' × ');
}
const p2StructureWeight=product=>p2StructureMeasure(product?.details?.gross_weight_kg);
// 10/12/2026, Marco: a Estrutura mostra o código sem o armazém (dg126, a004 e, na linha do composto, dg126+a004),
// como o resto da página. O produto é um só na base; quem põe o armazém é o retrato que o servidor entrega de cada
// armazém (o composto aberto no .ci vem como dg126.ci+a004.ci, com as peças no .ci). A peça só segue com o armazém
// quando ele é OUTRO que não o do composto aberto (a peça presa a outro armazém: bp001+a019+a020 usa a019.pi) — a
// tag só entra quando necessário. Só a exibição: o campo escondido e o que grava seguem com o código inteiro.
function p2StructureCode(sku,kitSku){
 const tags=numeroTags(),tag=p2TagOf(sku,tags);
 if(!tag)return String(sku??'');
 const kit=numeroLer(kitSku,'',tags);
 return kit.escrita&&kit.tag===tag?numeroEscrito(sku,tags):String(sku??'');
}
const p2StructureOptions=(selected,kitSku)=>state.products.map(p=>`<option value="${esc(p.sku)}"${p.sku===selected?' selected':''}>${esc(p.name)} · ${esc(p2StructureCode(p.sku,kitSku))}</option>`).join('');
function p2StructureRow(part,index,consulta,novo=false,kitSku=''){
 const f=p2PartFigures(part.sku,part.quantity),off=consulta?' disabled':'',name=f.part?.name||part.sku;
 const comp=novo?`<select name="sku" aria-label="Componente"${off}>${p2StructureOptions(part.sku,kitSku)}</select>`:`<span class="p2-estrutura-nome" title="${esc(name)}">${esc(name)}</span><input type="hidden" name="sku" value="${esc(part.sku)}">`;
 return `<tr data-p2-estrutura-linha data-quantidade="${esc(part.quantity)}"><td class="p2-estrutura-n">${index+1}</td><td class="p2-estrutura-comp${novo?'':' desc-inteira'}">${comp}</td><td data-p2-estrutura-sku>${esc(p2StructureCode(part.sku,kitSku))}</td><td class="num"><input name="quantity" class="p2-estrutura-qtde" inputmode="decimal" autocomplete="off" aria-label="Qtde" value="${esc(p2Num(f.q))}"${off}></td><td class="num" data-p2-estrutura-medida>${p2StructureDimensions(f.part)}</td><td class="num" data-p2-estrutura-peso>${p2StructureWeight(f.part)}</td><td class="num" data-p2-estrutura-estoque>${p2Num(f.stock)}</td><td class="num" data-p2-estrutura-custo>${p2Num(f.cost)}</td><td class="num" data-p2-estrutura-total>${p2Num(f.total)}</td><td class="p2-estrutura-acao"><button type="button" class="p2-estrutura-del" data-p2-estrutura-del aria-label="Tirar a peça" title="Tirar a peça"${off}>${icon('trash')}</button></td></tr>`;
}
function productStructureEditor(product,consulta,tipo){
 const structure=productStructureOf(product),rows=p2StructureOrder(product.sku,structure.components);
 let total=0,cap=null;
 for(const c of rows){const f=p2PartFigures(c.sku,c.quantity);total+=f.total;cap=cap===null?f.cap:Math.min(cap,f.cap);}
 const head=['nº','Componente','Código (SKU)','Qtde','Medida (cm)','Peso (kg)','Estoque','Preço custo','Preço custo total',''].map((h,i)=>`<th${i===0?' class="p2-estrutura-n"':i>=3&&i<=8?' class="num"':''}>${h}</th>`).join('');
 const history=structure.history?.length?`<details class="p2-estrutura-historico"><summary>Histórico da estrutura (${structure.history.length} registros recentes)</summary>${table(['Versão','Quando','Responsável','Motivo','Componentes'],structure.history.map(h=>`<tr><td>${h.version}</td><td>${when(h.created_at)}</td><td>${esc(h.data.actor||'Base anterior')}</td><td>${esc(h.data.reason||'Composição anterior')}</td><td>${h.data.components.map(i=>`${qty(i.quantity)} × <span data-p2-estrutura-cod="${esc(i.sku)}">${esc(p2StructureCode(i.sku,product.sku))}</span>`).join('<br>')}</td></tr>`).join(''))}</details>`:'';
 return `<div class="p2-estrutura-tipo-linha"><div class="product-head-cell" data-campo="tipo_estoque">${tipo||''}</div></div><div class="p2-estrutura-moldura"><table class="p2-estrutura"><thead><tr>${head}</tr></thead><tbody data-p2-estrutura-linhas data-p2-estrutura-de="${esc(product.sku)}">${rows.map((c,i)=>p2StructureRow(c,i,consulta,false,product.sku)).join('')}</tbody><tfoot><tr class="p2-estrutura-kit" data-p2-estrutura-kit><td></td><td>Produto composto</td><td data-p2-estrutura-kit-sku>${esc(numeroEscrito(product.sku))}</td><td></td><td class="num" data-p2-estrutura-kit-medida>${p2StructureDimensions(product)}</td><td class="num" data-p2-estrutura-kit-peso>${p2StructureWeight(product)}</td><td class="num" data-p2-estrutura-kit-estoque>${p2Num(cap??0)}</td><td></td><td class="num" data-p2-estrutura-kit-total>${p2Num(total)}</td><td></td></tr></tfoot></table></div><button type="button" class="p2-estrutura-add" data-p2-estrutura-add${consulta?' disabled':''}>+ Adicionar outro item</button>${history}`;
}
// Refaz as contas na hora (Qtde mudada, peça trocada, incluída ou tirada).
function p2StructureRecalc(section){
 if(!section)return;
 let total=0,cap=null;
 const kitSku=section.querySelector('[data-p2-estrutura-linhas]')?.dataset.p2EstruturaDe||'';
 [...section.querySelectorAll('[data-p2-estrutura-linha]')].forEach((row,i)=>{
  const sku=row.querySelector('[name=sku]').value,f=p2PartFigures(sku,p2RowQuantity(row));
  row.querySelector('.p2-estrutura-n').textContent=String(i+1);
  row.querySelector('[data-p2-estrutura-sku]').textContent=p2StructureCode(sku,kitSku);
  row.querySelector('[data-p2-estrutura-medida]').textContent=p2StructureDimensions(f.part);
  row.querySelector('[data-p2-estrutura-peso]').textContent=p2StructureWeight(f.part);
  row.querySelector('[data-p2-estrutura-estoque]').textContent=p2Num(f.stock);
  row.querySelector('[data-p2-estrutura-custo]').textContent=p2Num(f.cost);
  row.querySelector('[data-p2-estrutura-total]').textContent=p2Num(f.total);
  total+=f.total;cap=cap===null?f.cap:Math.min(cap,f.cap);
 });
 section.querySelector('[data-p2-estrutura-kit-estoque]').textContent=p2Num(cap??0);
 section.querySelector('[data-p2-estrutura-kit-total]').textContent=p2Num(total);
}
// As tags de Cadastros chegaram depois de a aba ser desenhada: os códigos da Estrutura são relidos (a linha do
// composto, o histórico e o seletor da linha nova; as peças, pelo p2StructureRecalc). Nada do que foi digitado muda.
function p2StructureTagsChegaram(){
 const section=document.querySelector('#product-edit-form [data-product-section=structure]'),body=section?.querySelector('[data-p2-estrutura-linhas]');
 if(!body)return;
 const kitSku=body.dataset.p2EstruturaDe||'',kit=section.querySelector('[data-p2-estrutura-kit-sku]');
 if(kit)kit.textContent=numeroEscrito(kitSku);
 for(const c of section.querySelectorAll('[data-p2-estrutura-cod]'))c.textContent=p2StructureCode(c.dataset.p2EstruturaCod,kitSku);
 for(const sel of body.querySelectorAll('select[name=sku]'))sel.innerHTML=p2StructureOptions(sel.value,kitSku);
 p2StructureRecalc(section);
}
document.addEventListener('click',e=>{
 const section=e.target.closest?.('[data-product-section=structure]');if(!section)return;
 const add=e.target.closest('[data-p2-estrutura-add]');
 if(add){if(add.disabled)return;const body=section.querySelector('[data-p2-estrutura-linhas]'),first=state.products[0]?.sku||'';body.insertAdjacentHTML('beforeend',p2StructureRow({sku:first,quantity:'1'},body.children.length,false,true,body.dataset.p2EstruturaDe||''));p2StructureRecalc(section);return;}
 const del=e.target.closest('[data-p2-estrutura-del]');
 if(del&&!del.disabled){del.closest('[data-p2-estrutura-linha]').remove();p2StructureRecalc(section);}
});
for(const kind of ['input','change'])document.addEventListener(kind,e=>{const section=e.target.closest?.('[data-product-section=structure]');if(section&&e.target.matches('[name=quantity],[name=sku]'))p2StructureRecalc(section);});
// O servidor exige o motivo (1 a 500 letras) para gravar a estrutura: pedido numa janela ao salvar.
function p2AskStructureReason(){
 return new Promise(resolve=>{
  const dialog=openProductDialog('p2-estrutura-motivo','Motivo da alteração da estrutura',`<p class="p2-dialog-info">A composição do produto composto mudou. O motivo fica no histórico da estrutura.</p><label>Motivo<input name="p2_estrutura_motivo" maxlength="500" autocomplete="off" placeholder="Explique a mudança nos componentes"></label><p class="p2-dialog-error" role="alert" hidden></p><div class="form-footer"><button type="button" class="secondary" data-p2-motivo="nao">Cancelar</button><button type="button" data-p2-motivo="sim">Salvar</button></div>`);
  let done=false;
  const end=v=>{if(done)return;done=true;resolve(v);if(dialog.isConnected){if(dialog.open&&dialog.close)dialog.close();else dialog.remove();}};
  const ok=()=>{const text=dialog.querySelector('[name=p2_estrutura_motivo]').value.trim(),box=dialog.querySelector('.p2-dialog-error');if(!text){box.textContent='Informe o motivo da alteração da estrutura.';box.hidden=false;return;}end(text);};
  dialog.addEventListener('click',e=>{const b=e.target.closest('[data-p2-motivo]');if(b){if(b.dataset.p2Motivo==='sim')ok();else end(null);}});
  dialog.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.name==='p2_estrutura_motivo'){e.preventDefault();ok();}});
  dialog.addEventListener('close',()=>end(null));
 });
}
// M-112 (27/11/2026): o alto do cadastro separado por afinidade, numa grade de 9 colunas em tela larga
// (bling-layout.css): 1) Nome | Cor | Formato | Código (SKU) | Situação, sem título; 2) CERTIFICADO
// (EAN | Modelo | Certificado | Número | Validade) e DIMENSÕES (Comprimento | Largura | Altura | Peso);
// 3) VENDA (Centro de custo | Categoria | Categoria de venda | Tag de envio | Condição | Custo (R$)
// | Condição de venda | DUIMP padrão). Fotos e Embalagem ficam no começo da aba Características.
// Cada caixa continua com `data-campo` (M-70).
// M-122 (28/11/2026): a Margem mín (%) saiu da tela (o DaVinci continua guardando e usando a margem_min:
// a tela só não mostra nem manda a chave) e no lugar dela entrou a Condição (menu de caixinhas, abaixo).
// M-123 (28/11/2026): a "Condição especial" passou a se chamar "Condição de venda" (só o texto; a chave
// condicao_especial e as rotas /condicoes continuam).
// M-126 (28/11/2026): na linha do título DIMENSÕES, encostado à direita, o quadro "Fotos medidas"
// (`cabeca`). Os três títulos (CERTIFICADO, DIMENSÕES, VENDA) ficam numa faixa de 34px
// (.product-group-head), com o texto embaixo e o traço de sempre, para continuarem iguais.
// M-187 (30/11/2026): Garantia (meses) depois de Validade: o CERTIFICADO com 6 caixas iguais na mesma
// largura de antes (bling-layout.css, --p2-colunas:6 só nele; DIMENSÕES não muda).
// M-211 (01/12/2026): a 1ª linha passa a Nome (3 colunas da grade; eram 5) | Composição | Produto modelo
// | Cor | Formato | Código (SKU) | Situação, e o CERTIFICADO a EAN | Certificado | Modelo do
// certificado | Número | Validade | Garantia (meses): o "Modelo" virou "Modelo do certificado" e foi
// para depois do Certificado.
// M-251 (02/12/2026): a 1ª linha passa a Nome (2 colunas da grade) | Composição | Produto modelo | Produto
// modelo fabricante | Cor | Formato | Código (SKU) | Situação. "Fotos medidas" sai da faixa do título
// DIMENSÕES (o título e o traço continuam na altura dos do CERTIFICADO e as caixas não saem do lugar) e
// vira a 4ª caixa de Características, depois de "Fotos salvado" (product-characteristics.js).
// M-276 (02/12/2026): VENDA passa a Centro de custo | Categoria | Categoria de venda | Tag de envio |
// Condição | Custo (R$) | Condição de venda | NCM | DUIMP padrão, uma coluna cada (a DUIMP perdeu a 2ª).
// O NCM é do DaVinci, como a DUIMP padrão (productNcmInput).
// M-358 (03/12/2026): todas as divisões com título: DESCRIÇÃO (a 1ª linha de antes), DIMENSÕES (à esquerda)
// ao lado de CERTIFICADO, e VENDA com 8 caixas. A Prioridade foi para a aba Envio, embaixo (productShipping).
// M-518/M-525 (06/12/2026): + Compras e Vendas, logo depois da Situação (productSwitchCell).
// M-533 (06/12/2026): NCM e DUIMP padrão saíram de VENDA para a aba Fiscal (productFiscal), iguais; VENDA fica com
// as 6 caixas de antes, na mesma ordem e largura (as 8 colunas continuam: o lugar das duas fica vazio no fim).
const productHeadLayout=[
 [{grupo:'descricao',titulo:'DESCRIÇÃO',campos:['nome','composicao','produto_modelo','produto_modelo_fabricante','cor','formato','codigo','situacao','compras','vendas']}],
 [{grupo:'dimensoes',titulo:'DIMENSÕES',campos:['comprimento','largura','altura','peso']},{grupo:'certificado',titulo:'CERTIFICADO',campos:['ean','certificado','modelo','numero','validade','garantia']}],
 [{grupo:'venda',titulo:'VENDA',campos:['centro_custo','categoria','categoria_venda','condicao','custo','condicao_especial']}],
];
const productCell=(campo,cells)=>`<div class="product-head-cell" data-campo="${campo}">${cells[campo]||''}</div>`;
function productGroup(grupo,titulo,inner,cabeca=''){return `<section class="product-group" data-grupo="${grupo}"><div class="product-group-head"><h3 class="product-group-title">${titulo}</h3>${cabeca}</div><div class="product-group-cells">${inner}</div></section>`;}
function productHead(cells,product){
 return productHeadLayout.map((row,index)=>`<div class="product-head-row" data-linha="${index+1}">${row.map(g=>{const inner=g.campos.map(c=>productCell(c,cells)).join('');return g.grupo?productGroup(g.grupo,g.grupo==='dimensoes'&&product?.kind==='kit'?'DIMENSÕES · AUTOMÁTICO PELA ESTRUTURA':g.titulo,inner,g.cabeca&&cells[g.cabeca]?productCell(g.cabeca,cells):''):inner;}).join('')}</div>`).join('');
}
// M-366 (03/12/2026): a aba Envio (sem título, como a Especificações) é a tabela das tags (productEnvio).
const productShipping=cells=>`<section class="product-group" data-grupo="envio"><div class="product-group-cells">${productCell('prioridade',cells)}</div></section>`;
// M-533 (06/12/2026): a aba Fiscal, a última (sem título, como a Envio e a Especificações): uma linha com Origem
// fiscal (larga) | NCM | DUIMP padrão * (larga). NCM e DUIMP padrão vieram de VENDA com os mesmos valores, regras,
// travas, asterisco e gravação (productNcmInput, productRulesCells); a Origem fiscal é a de p2OrigemValue.
// 07/12/2026 (M-600): no Composto, "NCM" e "DUIMP padrão" sem o " *" (p2FiscalObrigatorio).
const P2_FISCAL=['origem_fiscal','ncm','duimp_padrao'];
const productFiscal=cells=>`<section class="product-group" data-grupo="fiscal"><div class="product-group-cells">${P2_FISCAL.map(c=>productCell(c,cells)).join('')}</div></section>`;
// M-125 (28/11/2026): 14 campos obrigatórios — Modelo, Certificado, Número, Validade, as quatro medidas
// (a caixa Real), Centro de custo, Categoria, Categoria de venda, Tag de envio, Custo (R$) e DUIMP
// padrão. SÓ UMA MARCA NA TELA: " *" no rótulo e a marca data-p2-obrigatorio ("vazio"/"ok") na caixa.
// Nada é recusado nem preenchido: o "Salvar produto", o product.update e o que grava na hora continuam
// iguais (sem o atributo required).
// M-141 (28/11/2026): a borda vermelha do obrigatório vazio saiu (só CSS): a caixa fica igual à de um
// campo não obrigatório; o " *", a marca e as dicas continuam.
// M-142 (28/11/2026): Certificado, Número e Validade deixaram de ser obrigatórios (sem " *", sem marca
// e sem dica): sobram 11. M-366 (03/12/2026): a caixa Tag de envio saiu: 10.
// Vazio = sem texto, "—", "Sem categoria", Custo ou medida em branco ou zero. Herdado (Centro de custo
// do departamento, DUIMP da categoria de venda, em cinza) conta como preenchido. Valor que ainda não
// chegou ou não pôde ser lido (DaVinci carregando ou fora) não é marcado. Dica só em Modelo, Categoria
// de venda, Custo e medidas, e só enquanto vazios: a de hoje + a frase, na caixa e no bloco do campo
// (a caixa travada não recebe o mouse no modo Consulta).
// 07/12/2026 (M-595): o " *" fica SÓ nos 11 obrigatórios do dono: Nome, Cor, Formato, Código (SKU), Centro
// de custo, Categoria, Categoria de venda, Condição, Custo (R$), NCM (aba Fiscal) e DUIMP padrão. Ganham
// o " *" e a marca: Cor, Formato, Código (SKU), Condição e NCM (o NCM fiscal do ERP, em cinza, conta como
// preenchido, como a DUIMP herdada). Perdem o " *", a marca e a dica "Obrigatório.": Comprimento,
// Largura, Altura e Peso (a caixa Real) e o Modelo do certificado (com ou sem certificado). Nenhum outro
// rótulo tem " *". Continua só a marca: nada novo é recusado ao fechar (só o Nome vazio, como antes).
// Dica de obrigatório agora só na Categoria de venda e no Custo.
// 07/12/2026 (M-600): no Composto, o NCM e a DUIMP padrão saem da lista (sem " *" e sem a marca): ficam 9.
const P2_DICA_LINHA='Obrigatório. Vem da linha da tela Vendas.';
// M-143: sem linha na Tabela de Preços, a categoria de venda é escolhida no produto.
const P2_DICA_VENDA_PRODUTO='Obrigatório. Sem linha na tela Vendas, fica guardada no produto.';
// M-525 (06/12/2026): depois da carga inicial de Vendas, a categoria de venda é a do produto também com linha.
const P2_DICA_VENDA_PRODUTO_LINHA='Obrigatório. Fica guardada no produto (a linha da tela Vendas não muda).';
const P2_DICA_BLING='Obrigatório. Vem do Bling até a troca.';
// 03/12/2026: com a ponte do Bling cortada no Estoque (product-stock.js, estoqueProprio) nada mais vem de lá.
function p2DicaBling(){return typeof estoqueProprio==='function'&&estoqueProprio()?'Obrigatório.':P2_DICA_BLING;}
const p2EmBranco=v=>!String(v??'').trim();
const p2SemNumero=v=>{const t=p2Decimal(v);return !t||Number(t)===0;};
const p2Juntar=(...partes)=>partes.filter(Boolean).join('\n');
const p2Marca=vazio=>vazio===null||vazio===undefined?'':` data-p2-obrigatorio="${vazio?'vazio':'ok'}"`;
// A marca acompanha o que é digitado (Custo, NCM, DUIMP padrão): preencheu, some; esvaziou, volta.
// 07/12/2026 (M-600): "medida Real" virou "NCM" (as medidas perderam a marca na M-595); no Composto o NCM e a
// DUIMP padrão não têm a marca, e aqui nada muda (sem data-p2-obrigatorio, sai logo no começo).
function p2Remarcar(input){
 if(!input.hasAttribute('data-p2-obrigatorio'))return;
 const vazio=input.dataset.p2Conta==='numero'?p2SemNumero(input.value):p2EmBranco(input.value)&&!input.hasAttribute('data-p2-herdado');
 input.dataset.p2Obrigatorio=vazio?'vazio':'ok';
 const dica=input.dataset.p2Dica;if(!dica)return;
 const title=p2Juntar(input.dataset.p2Titulo,vazio&&dica),bloco=input.closest('[data-p2-medida-real]')||input.closest('label');
 for(const el of [input,bloco])if(el){if(title&&(vazio||el===input))el.title=title;else el.removeAttribute('title');}
}
for(const kind of ['input','change'])document.addEventListener(kind,e=>{const input=e.target.closest?.('#product-edit-form [data-p2-obrigatorio]');if(input&&input.matches('input'))p2Remarcar(input);});
// M-71 (26/11/2026): EAN, Modelo, Certificado, Número e Validade, só para leitura, lidos da Tabela de
// Preços do DaVinci e do certificado do produto (price_table.for_sku: ean, model, certificate,
// certificate_number, certificate_valid_until em dd/mm/aaaa). Campo que não vem (produto sem linha,
// sem certificado ou a cópia antiga da Tabela de Preços, sem a Validade) = caixa vazia. Este EAN é o
// da Tabela de Preços; o GTIN do cadastro, que vai na nota, não muda e continua guardado.
// M-142 (28/11/2026): Modelo digitável e Certificado escolhido no cadastro, também no produto SEM linha
// na Tabela de Preços. Tudo vem do DaVinci (GET /api/produto-regras: modelo, modelo_efetivo,
// modelo_origem, modelo_travado e o bloco certificado), com a mesma regra da lista e do ERP:
//  - Modelo: caixa digitável (só o administrador; também no modo Consulta) que grava ao sair dela, como
//    a DUIMP padrão (PUT modelo, só quando mudou; em branco apaga o digitado). Mostra o que vale: o
//    modelo do certificado com NÚMERO e modelo (travado) > o digitado > o da linha da Tabela de Preços
//    (sem digitado, abre com o da linha). O digitado fica guardado no DaVinci e volta quando o
//    certificado sai. Continua obrigatório: o " *" e a dica enquanto vazio, sem bloquear nada.
//  - Certificado (menu, ao lado): caixa sem seta, mostra só o tipo ("Anatel"). Ver p2ChooseCertificado.
//  - Número e Validade: sempre só leitura, os da certificação; sem ela, vazios.
// Certificado, Número e Validade não são obrigatórios. Sem resposta do DaVinci (carregando ou fora), as
// caixas mostram o que a cópia da Tabela de Preços do ERP tem (price_table), travadas e sem marca.
// M-186 (30/11/2026): o EAN deixa de ser só leitura e fica no molde do Modelo: digitado pelo
// administrador (também no modo Consulta: classe p2-regra), guardado no DaVinci (PUT ean, só os
// algarismos) pelo código sem a tag, e mostra o que vale (GET: ean, ean_efetivo, ean_origem): o
// digitado, senão o da linha da Tabela de Preços. Grava ao sair da caixa ou com Enter (só quando
// mudou); Esc volta ao que era; em branco apaga o digitado. A tela confere antes, com as mesmas
// mensagens do DaVinci (p2EanLimpo). EAN que vale também em outro código grava e o aviso dele vem
// junto (ean_aviso). Quem não é administrador vê travado. Sem name: nunca vai no "Salvar produto";
// o GTIN do cadastro (o da nota) continua outro campo e aparece na dica quando é diferente.
// M-187 (30/11/2026): Garantia (meses), só leitura, depois de Validade: a da linha da Tabela de Preços
// (GET: linha.garantia_meses, linha.nome, garantia_origem, garantia_certificado); sem resposta do DaVinci, a da cópia do
// ERP (price_table.warranty_months), como Número e Validade.
// M-211 (01/12/2026): o Modelo vira "Modelo do certificado *" (aria-label "Modelo do certificado"), logo
// depois do Certificado. Produto SEM certificado (o bloco certificado do DaVinci sem id; o servidor já
// devolve modelo_efetivo vazio, M-210 item 5): a caixa fica vazia e travada (fundo cinza), sem o " *",
// sem a marca de obrigatório e com a dica "Sem certificado: vazio." (como Número e Validade). Na reserva
// de quando o DaVinci não responde, o mesmo quando a cópia da Tabela de Preços do ERP não tem
// certificado (nunca o modelo da linha). Com certificado: como antes (digitável, travado pelo certificado
// com número e modelo, obrigatório).
const P2_SEM_CERTIFICADO='Sem certificado: vazio.';
const P2_NAO_LEU='Não consegui ler do DaVinci agora. Feche e abra o produto de novo.';
const productModeloSaving=new Set();
const productEanSaving=new Set();
const P2_EAN_FORMATO='EAN inválido: use só números, com 8, 12, 13 ou 14 dígitos. Nada foi gravado.';
const P2_EAN_DIGITO='EAN inválido: o último número (dígito verificador) não confere. Nada foi gravado.';
// A conta do DaVinci (services/produto_ean.limpar): tira espaços e hífens; só algarismos; 8, 12, 13 ou
// 14 dígitos; dígito verificador GS1 (pesos 3 e 1 a partir da direita); tudo zero recusado. → {ean}
// (só os algarismos; null = em branco) ou {erro} (a mensagem da tela).
function p2EanLimpo(text){
 const raw=String(text??'');if(!raw.trim())return {ean:null};
 const t=raw.replace(/[\s-]+/g,'');
 if(!/^[0-9]+$/.test(t)||![8,12,13,14].includes(t.length))return {erro:P2_EAN_FORMATO};
 if(/^0+$/.test(t))return {erro:P2_EAN_DIGITO};
 let soma=0;for(let i=t.length-2,peso=3;i>=0;i--,peso=4-peso)soma+=Number(t[i])*peso;
 return (10-soma%10)%10===Number(t[t.length-1])?{ean:t}:{erro:P2_EAN_DIGITO};
}
function productCertInfo(product){
 const kept=productRulesData[product.sku],d=kept?.state==='ok'?kept.data:null;
 const c=d&&d.certificado&&typeof d.certificado==='object'?d.certificado:null;
 return {d,c,busy:!kept||kept.state==='loading',t:product.price_table||{}};
}
function productModeloState(product){
 const {d,c,busy,t}=productCertInfo(product);
 if(!d){
  if(!String(t.certificate||'').trim()&&!String(t.certificate_number||'').trim())return {value:'',titulo:busy?'':p2Juntar(P2_SEM_CERTIFICADO,P2_NAO_LEU),disabled:true,busy,placeholder:busy?'…':''};
  const value=String(t.model||'');return {value,titulo:busy?'':p2Juntar(value&&'Lido da tela Vendas do DaVinci',P2_NAO_LEU),disabled:true,busy,placeholder:busy&&!value?'…':''};
 }
 if(!c?.id)return {value:'',titulo:P2_SEM_CERTIFICADO,disabled:true,busy:false,placeholder:''};
 const value=String(d.modelo_efetivo??''),edit=!!d.pode_editar,travado=!!d.modelo_travado,todas=`Vale para o código ${d.sku_base} em todas as tags.`;
 let titulo;
 if(travado)titulo=`Vem do certificado (${c?.rotulo||c?.tipo||'—'}): com número, o modelo é o dele e trava. Para digitar, tire o certificado.`;
 else if(d.modelo_origem==='digitado')titulo=`Digitado para este produto. ${todas}${edit?' Em branco apaga o digitado (volta o da linha da tela Vendas, se ela tiver).':''}`;
 else if(d.modelo_origem==='linha')titulo=`O da linha da tela Vendas (nada digitado).${edit?` Digitado, vale para o código ${d.sku_base} em todas as tags.`:''}`;
 else titulo=todas;
 if(!edit)titulo+='\nSó o administrador altera.';
 return {value,titulo,disabled:!edit||travado,busy:productModeloSaving.has(product.sku),placeholder:''};
}
// 07/12/2026 (M-595): "Modelo do certificado" sem " *", sem a marca e sem a dica "Obrigatório.", com ou sem
// certificado; a dica de cada caso (productModeloState) continua.
function productModeloInput(product){
 const m=productModeloState(product);
 return `<label class="p2-regra">Modelo do certificado<input data-p2-modelo maxlength="120" autocomplete="off" aria-label="Modelo do certificado" value="${esc(m.value)}" placeholder="${esc(m.placeholder)}" title="${esc(m.titulo)}"${m.disabled?' disabled':''}${m.busy?' aria-busy="true"':''}></label>`;
}
// M-186: o EAN como o Modelo. A dica: a de cada origem (+ o GTIN do cadastro, quando é outro); quem não é
// administrador, "Só o administrador altera.". Também no rótulo: a caixa travada não recebe o mouse no
// modo Consulta. M-529 (fechamento): a do digitado sem "(volta o da linha da tela Vendas, se ela tiver)" — com a
// carga do EAN gravada (a marca ean_m529) o da linha não volta mais; "Em branco apaga o digitado." vale antes e
// depois dela (antes, o da linha aparece com a dica dele).
function productEanState(product){
 const {d,t}=productCertInfo(product),kept=productRulesData[product.sku],busy=!kept||kept.state==='loading';
 const gtin=String((product.details||{}).gtin||''),nota=v=>gtin&&gtin!==v?` O GTIN do cadastro, que vai na nota, é ${gtin}.`:'';
 if(!d){const value=String(t.ean||''),lido=value||gtin?`Lido da tela Vendas do DaVinci.${nota(value)}`:'';return {value,titulo:busy?lido:p2Juntar(lido,P2_NAO_LEU),disabled:true,busy,placeholder:busy&&!value?'…':''};}
 const value=String(d.ean_efetivo??''),edit=!!d.pode_editar,b=d.sku_base;
 let titulo;
 if(d.ean_origem==='digitado')titulo=`Digitado para este produto. Vale para o código ${b} em todas as tags. Em branco apaga o digitado.`;
 else if(d.ean_origem==='linha')titulo=`O da linha da tela Vendas (nada digitado). Digitado, vale para o código ${b} em todas as tags.`;
 else titulo=`Nada digitado. Digitado, vale para o código ${b} em todas as tags.`;
 titulo+=nota(value);
 if(!edit)titulo+='\nSó o administrador altera.';
 return {value,titulo,disabled:!edit,busy:productEanSaving.has(product.sku),placeholder:''};
}
function productEanInput(product){
 const e=productEanState(product),title=e.titulo?` title="${esc(e.titulo)}"`:'';
 return `<label class="p2-regra"${title}>EAN<input data-p2-ean inputmode="numeric" maxlength="20" autocomplete="off" aria-label="EAN" value="${esc(e.value)}" placeholder="${esc(e.placeholder)}"${title}${e.disabled?' disabled':''}${e.busy?' aria-busy="true"':''}></label>`;
}
// M-251 (02/12/2026): "Produto modelo fabricante" (1ª linha, entre Produto modelo e Cor), no molde do
// Modelo digitado da M-142: caixa de texto igual às vizinhas (até 60 letras, em todo tipo de produto) com
// o produto_modelo_fabricante do DaVinci (GET /api/produto-regras: pelo código sem a tag, em todas as
// tags; o kit tem o seu). M-514 (06/12/2026): vazia fica vazia — saiu o cinza com o modelo da China (o da
// Importação) que aparecia no lugar: mostra só o gravado. Grava ao sair da caixa ou com Enter
// (saveProductFabricante). Digitável no modo
// Consulta (classe p2-regra), sem name (fora do "Salvar produto") e sem deixar o cadastro "sujo"
// (productChanges não os lê). Trava (fundo cinza) como o Produto modelo: quem não é administrador ("Só o
// administrador altera."), carregando ou sem ler do DaVinci; NÃO depende do centro de custo. DaVinci de
// antes (GET sem a chave): travada, sem erro. A dica também no rótulo (a caixa travada não recebe o mouse
// no modo Consulta).
const productFabricanteSaving=new Set();
function productFabricanteState(product){
 const {d,busy,lock}=productMenuInfo(product);
 if(!d)return {value:'',placeholder:busy?'…':'',titulo:lock,disabled:true,busy};
 if(!Object.hasOwn(d,'produto_modelo_fabricante'))return {value:'',placeholder:'',titulo:'',disabled:true,busy:false};
 const titulo=p2Juntar(`Vale para o código ${d.sku_base} em todas as tags.`,lock);
 return {value:String(d.produto_modelo_fabricante??''),placeholder:'',titulo,disabled:!!lock,busy:productFabricanteSaving.has(product.sku)};
}
function productFabricanteInput(product){
 const f=productFabricanteState(product),title=f.titulo?` title="${esc(f.titulo)}"`:'';
 return `<label class="p2-regra"${title}>Produto modelo fabricante<input data-p2-fabricante maxlength="60" autocomplete="off" aria-label="Produto modelo fabricante" value="${esc(f.value)}" placeholder="${esc(f.placeholder)}"${title}${f.disabled?' disabled':''}${f.busy?' aria-busy="true"':''}></label>`;
}
// M-187: Garantia (meses), só leitura: a da linha (inteiro: "12", "3", "0"); vazia sem linha ou sem
// prazo. A dica diz de onde vem (a linha, o certificado que tem garantia, ou sem linha).
// M-525 (06/12/2026): depois da carga inicial de Vendas (garantia_do_produto do GET), a Garantia é DIGITADA no
// produto (garantia_meses do DaVinci, pelo código sem a tag; o kit tem a sua), de 0 a 120, como o NCM: caixa
// de texto, digitável no modo Consulta (classe p2-regra), sem name, grava ao sair da caixa ou com Enter (PUT só
// com garantia_meses, só quando mudou); em branco apaga; Esc desfaz; a tela confere antes (inteiro de 0 a 120).
// Só o administrador muda. Antes da carga (ou com ela desfeita), tudo como na M-187, mas sem o "muda em Vendas ›
// Produtos" (M-529: a sub-aba saiu; ali a caixa é só leitura).
const P2_GARANTIA_INVALIDA='Garantia (meses): um número inteiro de 0 a 120. Nada foi gravado.';
const productGarantiaSaving=new Set();
const p2Meses=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?'':String(Math.trunc(Number(v)));
function p2GarantiaLimpa(text){
 const t=String(text??'').trim();if(!t)return {meses:null};
 return /^[0-9]{1,3}$/.test(t)&&Number(t)<=120?{meses:Number(t)}:{erro:P2_GARANTIA_INVALIDA};
}
function productGarantiaState(product){
 const {d,c,t}=productCertInfo(product);
 if(!d)return {value:p2Meses(t.warranty_months),titulo:'Lido da tela Vendas do DaVinci'};
 if(d.garantia_do_produto){
  const edit=!!d.pode_editar,value=p2Meses(d.garantia_meses);
  return {value,digitavel:true,disabled:!edit,busy:productGarantiaSaving.has(product.sku),titulo:`Digitada no produto, de 0 a 120 (0 = sem garantia). Vale para o código ${d.sku_base} em todas as tags.${value?' Em branco apaga.':''}${edit?'':'\nSó o administrador altera.'}`};
 }
 const l=d.linha&&typeof d.linha==='object'?d.linha:null,muda='Só leitura.';
 if(!l)return {value:'',titulo:'Sem linha na tela Vendas: garantia não cadastrada. Só leitura.'};
 const value=p2Meses(l.garantia_meses);
 // O certificado que dá a garantia é o DA LINHA (garantia_certificado), que pode não ser o do menu
 // (c, o da família do código); sem o campo (DaVinci de antes), o do menu.
 const doCert='garantia_certificado' in d?d.garantia_certificado:(c?.rotulo||c?.tipo);
 if(d.garantia_origem==='certificado')return {value,titulo:`Do certificado ${doCert||'—'}: vale para todos os produtos dele. ${muda}`};
 return {value,titulo:`Da linha da tela Vendas (${l.nome||''}): vale para todas as cores da linha${value==='0'?'; 0 = sem garantia':''}. ${muda}`};
}
function productReferenceCells(product){
 const {d,c,t}=productCertInfo(product),from='Lido da tela Vendas do DaVinci';
 const read=(label,value,title=from)=>`<label>${label}<input value="${esc(value??'')}" disabled title="${esc(title)}"></label>`;
 const daCert=d?(c?.id?`Da certificação ${c.rotulo||c.tipo||''} (Compras › Certificações). Só leitura.`:'Sem certificado: vazio.'):from;
 const g=productGarantiaState(product);
 return {
  ean:productEanInput(product),
  modelo:productModeloInput(product),
  numero:read('Número',d?c?.numero:t.certificate_number,daCert),
  validade:read('Validade',d?c?.validade:t.certificate_valid_until,daCert),
  garantia:g.digitavel?`<label class="p2-regra" title="${esc(g.titulo)}">Garantia (meses)<input data-p2-garantia inputmode="numeric" maxlength="3" autocomplete="off" aria-label="Garantia (meses)" value="${esc(g.value)}" title="${esc(g.titulo)}"${g.disabled?' disabled':''}${g.busy?' aria-busy="true"':''}></label>`:`<label title="${esc(g.titulo)}">Garantia (meses)<input value="${esc(g.value)}" disabled title="${esc(g.titulo)}"></label>`,
  // M-251: fica na 1ª linha, mas é digitável como o EAN e o Modelo e renova junto com eles.
  produto_modelo_fabricante:productFabricanteInput(product),
 };
}
// Põe no EAN, no Modelo, no Número, na Validade e na Garantia (M-251: e no Produto modelo fabricante) o
// que o DaVinci tem agora. A caixa digitável em que a pessoa está digitando (ou que está gravando) não
// muda, a não ser a que acabou de gravar (`gravou`: 'ean', 'modelo' ou 'produto_modelo_fabricante').
const P2_DIGITAVEIS={ean:['[data-p2-ean]',productEanSaving],modelo:['[data-p2-modelo]',productModeloSaving],produto_modelo_fabricante:['[data-p2-fabricante]',productFabricanteSaving],garantia:['[data-p2-garantia]',productGarantiaSaving]};
function refreshProductReferenceCells(gravou=''){
 const form=document.getElementById('product-edit-form'),product=state?.products?.find(p=>p.sku===editingProduct);
 if(!form||!product)return;
 const cells=productReferenceCells(product);
 for(const campo of ['ean','modelo','numero','validade','garantia','produto_modelo_fabricante']){
  const box=form.querySelector(`[data-campo=${campo}]`);if(!box)continue;
  const dig=P2_DIGITAVEIS[campo];
  if(dig&&campo!==gravou&&(dig[1].has(product.sku)||document.activeElement===box.querySelector(dig[0])))continue;
  box.innerHTML=cells[campo];
 }
}
// M-525: grava a Garantia (meses) digitada (só depois da carga inicial de Vendas). Recusa da tela ou do DaVinci:
// a caixa volta ao guardado e o motivo sai em vermelho.
function saveProductGarantia(input){
 const sku=editingProduct,kept=productRulesData[sku];
 if(kept?.state!=='ok'||!kept.data.pode_editar||!kept.data.garantia_do_produto||productGarantiaSaving.has(sku))return;
 const d=kept.data,antes=p2Meses(d.garantia_meses),limpo=p2GarantiaLimpa(input.value);
 if(limpo.erro){input.value=antes;productAutoFails++;message(limpo.erro,true);return;}
 if(String(limpo.meses??'')===antes){input.value=antes;return;}
 productGarantiaSaving.add(sku);input.setAttribute('aria-busy','true');
 rulesRequest('PUT',rulesUrl(sku),{garantia_meses:limpo.meses})
  .then(data=>{productRulesData[sku]={state:'ok',data};productRulesChanged=true;const v=p2Meses(data.garantia_meses);message(v?`Garantia de ${data.sku_base}: ${v} ${v==='1'?'mês':'meses'}.`:`Garantia de ${data.sku_base} apagada.`);})
  .catch(e=>message(e.message,true))
  .finally(()=>{productGarantiaSaving.delete(sku);if(editingProduct===sku)refreshProductReferenceCells('garantia');});
}
document.addEventListener('change',e=>{const input=e.target.closest?.('[data-p2-garantia]');if(input)saveProductGarantia(input);});
document.addEventListener('keydown',e=>{
 const input=e.target.closest?.('[data-p2-garantia]');if(!input)return;
 if(e.key==='Enter'){e.preventDefault();input.blur();}
 if(e.key==='Escape'){const d=productRulesData[editingProduct]?.data;if(d&&!productGarantiaSaving.has(editingProduct))input.value=p2Meses(d.garantia_meses);input.blur();}
});
// M-518/M-525/M-530 (06/12/2026): os interruptores Compras e Vendas do grupo DESCRIÇÃO, logo depois da Situação,
// com o mesmo desenho (label.product-switch) e os textos "Sim"/"Não". Moram no DaVinci (GET/PUT
// /api/produto-regras, chaves compras e vendas), pelo código sem a tag: todas as tags do número ligam e desligam
// juntas; o kit tem o seu. Gravam na hora, no clique (PUT só com a chave), sem name (fora do "Salvar produto" e
// sem deixar o cadastro "sujo"), também no modo Consulta (classe p2-regra). Só o administrador muda; os outros
// veem, travado, com "Só o administrador altera.". Compras é só do produto Simples: no kit (Composto — também a
// troca de Formato escolhida e não salva —, código com "+" ou o DaVinci dizendo compras_kit) fica apagado em
// "Não", sem clicar, com a dica P2_COMPRAS_KIT; o DaVinci recusa ligar ("Compras só vale para produto
// Simples."). Vendas vale para Simples e kit. Produto sem registro no DaVinci: Compras Não, Vendas Sim (M-530).
// Carregando ou sem ler do DaVinci: travados e sem texto (DaVinci de antes, sem as chaves: travados).
const P2_COMPRAS_KIT='Só para produto Simples. Ligado: o produto aparece na tela Compras.';
const P2_INTERRUPTOR={compras:{nome:'Compras',dica:'Ligado: o produto aparece na tela Compras.'},vendas:{nome:'Vendas',dica:'Ligado: o produto aparece na tela Vendas.'}};
const productSwitchSaving=new Set();
const p2EhKit=product=>product.kind==='kit'||String(product.sku||'').includes('+')||!!p2FormatoDe(product.sku);
// 07/12/2026 (M-600): pedido do dono — "quando o produto for composto não precisa exigir NCM e DUIMP, pois o
// faturador pega as informações do produto simples". No Composto (p2EhKit como está: kind kit, código com "+" ou
// a troca para Composto ainda não salva) o NCM e a DUIMP padrão ficam SEM " *" e sem a marca data-p2-obrigatorio;
// continuam à vista e digitáveis, com o cinza de hoje (NCM fiscal do ERP; DUIMP herdada das peças). No Simples
// (também com a troca para Composto desfeita antes de salvar), como na M-595: os dois com " *". Os outros 9
// obrigatórios não mudam. Só a tela: a nota do kit e a trava M-301…M-308 (nf_falta_duimp_ncm) continuam iguais.
const p2FiscalObrigatorio=product=>!p2EhKit(product);
function productSwitchState(product,campo){
 const kept=productRulesData[product.sku],d=kept?.state==='ok'?kept.data:null,busy=!kept||kept.state==='loading';
 if(campo==='compras'&&(p2EhKit(product)||!!d?.compras_kit))return {on:false,disabled:true,apagado:true,titulo:P2_COMPRAS_KIT,busy:false};
 if(!d)return {on:null,disabled:true,titulo:busy?'':P2_NAO_LEU,busy};
 if(!Object.hasOwn(d,campo))return {on:null,disabled:true,titulo:'',busy:false};
 const edit=!!d.pode_editar;
 return {on:!!d[campo],disabled:!edit,busy:productSwitchSaving.has(`${product.sku}|${campo}`),titulo:`${P2_INTERRUPTOR[campo].dica} Vale para o código ${d.sku_base} em todas as tags.${edit?'':'\nSó o administrador altera.'}`};
}
function productSwitchCell(product,campo){
 const s=productSwitchState(product,campo),nome=P2_INTERRUPTOR[campo].nome,title=s.titulo?` title="${esc(s.titulo)}"`:'';
 const texto=s.on===null?(s.busy?'…':''):s.on?'Sim':'Não';
 return `<label class="product-switch p2-regra${s.apagado?' is-apagado':''}"${title}>${nome}<span><input type="checkbox" data-p2-interruptor="${campo}" aria-label="${nome}"${s.on?' checked':''}${s.disabled?' disabled':''}${s.busy?' aria-busy="true"':''}${title}><i></i><small data-p2-interruptor-texto>${texto}</small></span></label>`;
}
function refreshProductSwitchCells(){
 const form=document.getElementById('product-edit-form'),product=state?.products?.find(p=>p.sku===editingProduct);
 if(!form||!product)return;
 for(const campo of ['compras','vendas']){const box=form.querySelector(`[data-campo=${campo}]`);if(box)box.innerHTML=productSwitchCell(product,campo);}
}
function saveProductSwitch(input){
 const sku=editingProduct,campo=input.dataset.p2Interruptor,kept=productRulesData[sku],chave=`${sku}|${campo}`,product=state?.products?.find(p=>p.sku===sku);
 const quer=input.checked;
 if(kept?.state!=='ok'||!kept.data.pode_editar||!Object.hasOwn(kept.data,campo)||productSwitchSaving.has(chave)||(campo==='compras'&&quer&&(kept.data.compras_kit||(product&&p2EhKit(product))))){input.checked=!quer;return;}
 const nome=P2_INTERRUPTOR[campo].nome;
 productSwitchSaving.add(chave);input.setAttribute('aria-busy','true');
 const texto=input.closest('label')?.querySelector('[data-p2-interruptor-texto]');if(texto)texto.textContent=quer?'Sim':'Não';
 rulesRequest('PUT',rulesUrl(sku),{[campo]:quer})
  .then(data=>{productRulesData[sku]={state:'ok',data};productRulesChanged=true;message(`${nome} de ${data.sku_base}: ${data[campo]?'Sim':'Não'}.`);})
  .catch(e=>message(e.message,true))
  .finally(()=>{productSwitchSaving.delete(chave);if(editingProduct===sku)refreshProductSwitchCells();});
}
document.addEventListener('change',e=>{const input=e.target.closest?.('[data-p2-interruptor]');if(input)saveProductSwitch(input);});
function saveProductModelo(input){
 const sku=editingProduct,kept=productRulesData[sku];
 // M-211: sem certificado a caixa fica travada (e vazia): nada a gravar.
 if(kept?.state!=='ok'||!kept.data.pode_editar||kept.data.modelo_travado||!kept.data.certificado?.id||productModeloSaving.has(sku))return;
 const d=kept.data,typed=input.value.trim(),efetivo=String(d.modelo_efetivo??'');
 if(typed===efetivo){input.value=efetivo;p2Remarcar(input);return;}
 // Em branco sem nada digitado guardado: não há o que apagar (continua o da linha).
 if(!typed&&(d.modelo??null)===null){input.value=efetivo;p2Remarcar(input);if(efetivo)message(`Modelo de ${d.sku_base}: nada digitado; vale o da linha da tela Vendas (${efetivo}).`);return;}
 productModeloSaving.add(sku);input.setAttribute('aria-busy','true');
 rulesRequest('PUT',rulesUrl(sku),{modelo:typed||null})
  .then(data=>{productRulesData[sku]={state:'ok',data};productRulesChanged=true;message(typed?`Modelo de ${data.sku_base}: ${data.modelo_efetivo??typed}.`:`Modelo digitado de ${data.sku_base} apagado${data.modelo_efetivo?`: vale o da linha da tela Vendas (${data.modelo_efetivo})`:''}.`);})
  .catch(e=>message(e.message,true))
  .finally(()=>{productModeloSaving.delete(sku);if(editingProduct===sku)refreshProductReferenceCells('modelo');});
}
document.addEventListener('change',e=>{const input=e.target.closest?.('[data-p2-modelo]');if(input)saveProductModelo(input);});
document.addEventListener('keydown',e=>{
 const input=e.target.closest?.('[data-p2-modelo]');if(!input)return;
 if(e.key==='Enter'){e.preventDefault();input.blur();}
 if(e.key==='Escape'){const d=productRulesData[editingProduct]?.data;if(d&&!productModeloSaving.has(editingProduct)){input.value=String(d.modelo_efetivo??'');p2Remarcar(input);}input.blur();}
});
// M-251: grava o Produto modelo fabricante ao sair da caixa (Enter sai da caixa): PUT só com essa chave e
// só quando mudou (fora os espaços das pontas); em branco manda null (apaga, e o cinza volta). Recusa do
// DaVinci: a mensagem dele, em vermelho, e a caixa volta ao guardado.
function saveProductFabricante(input){
 const sku=editingProduct,kept=productRulesData[sku];
 if(kept?.state!=='ok'||!kept.data.pode_editar||!Object.hasOwn(kept.data,'produto_modelo_fabricante')||productFabricanteSaving.has(sku))return;
 const d=kept.data,guardado=String(d.produto_modelo_fabricante??''),typed=input.value.trim();
 if(typed===guardado){input.value=guardado;return;}
 productFabricanteSaving.add(sku);input.setAttribute('aria-busy','true');
 rulesRequest('PUT',rulesUrl(sku),{produto_modelo_fabricante:typed||null})
  .then(data=>{productRulesData[sku]={state:'ok',data};productRulesChanged=true;const v=data.produto_modelo_fabricante;message(v?`Produto modelo fabricante de ${data.sku_base}: ${v}.`:`Produto modelo fabricante de ${data.sku_base} apagado.`);})
  .catch(e=>message(e.message,true))
  .finally(()=>{productFabricanteSaving.delete(sku);if(editingProduct===sku)refreshProductReferenceCells('produto_modelo_fabricante');});
}
document.addEventListener('change',e=>{const input=e.target.closest?.('[data-p2-fabricante]');if(input)saveProductFabricante(input);});
document.addEventListener('keydown',e=>{
 const input=e.target.closest?.('[data-p2-fabricante]');if(!input)return;
 if(e.key==='Enter'){e.preventDefault();input.blur();}
 if(e.key==='Escape'){const d=productRulesData[editingProduct]?.data;if(d&&!productFabricanteSaving.has(editingProduct))input.value=String(d.produto_modelo_fabricante??'');input.blur();}
});
// M-186: grava o EAN ao sair da caixa (só quando mudou). A tela confere antes (p2EanLimpo): recusado, a
// caixa volta ao que era e o motivo aparece em vermelho, sem chamar o DaVinci.
function saveProductEan(input){
 const sku=editingProduct,kept=productRulesData[sku];
 if(kept?.state!=='ok'||!kept.data.pode_editar||productEanSaving.has(sku))return;
 const d=kept.data,efetivo=String(d.ean_efetivo??''),typed=input.value.trim();
 if(typed===efetivo){input.value=efetivo;return;}
 const limpo=p2EanLimpo(typed);
 if(limpo.erro){input.value=efetivo;productAutoFails++;message(limpo.erro,true);return;}
 if(limpo.ean===efetivo){input.value=efetivo;return;}
 // Em branco sem nada digitado guardado: não há o que apagar (continua o da linha, se houver).
 if(limpo.ean===null&&(d.ean??null)===null){input.value=efetivo;if(efetivo)message(`EAN de ${d.sku_base}: nada digitado; vale o da linha da tela Vendas (${efetivo}).`);return;}
 productEanSaving.add(sku);input.setAttribute('aria-busy','true');
 rulesRequest('PUT',rulesUrl(sku),{ean:limpo.ean})
  .then(data=>{productRulesData[sku]={state:'ok',data};productRulesChanged=true;const aviso=typeof data.ean_aviso==='string'&&data.ean_aviso?' '+data.ean_aviso:'';message(limpo.ean?`EAN de ${data.sku_base}: ${data.ean_efetivo??limpo.ean}.${aviso}`:data.ean_efetivo?`EAN digitado de ${data.sku_base} apagado: vale o da linha da tela Vendas (${data.ean_efetivo}).`:`EAN digitado de ${data.sku_base} apagado.`);})
  .catch(e=>message(e.message,true))
  .finally(()=>{productEanSaving.delete(sku);if(editingProduct===sku)refreshProductReferenceCells('ean');});
}
document.addEventListener('change',e=>{const input=e.target.closest?.('[data-p2-ean]');if(input)saveProductEan(input);});
document.addEventListener('keydown',e=>{
 const input=e.target.closest?.('[data-p2-ean]');if(!input)return;
 if(e.key==='Enter'){e.preventDefault();input.blur();}
 if(e.key==='Escape'){const d=productRulesData[editingProduct]?.data;if(d&&!productEanSaving.has(editingProduct))input.value=String(d.ean_efetivo??'');input.blur();}
});
// M-72 (26/11/2026): Comprimento, Largura, Altura e Peso na linha 3. São os campos de sempre, sem
// campo novo: Comprimento = Profundidade (length_cm), Largura (width_cm), Altura (height_cm) e Peso =
// Peso Bruto (gross_weight_kg). As medidas aparecem em cm, como o cadastro guarda. Travadas no modo
// Consulta, como o resto do cadastro. Campo não mexido volta como veio (productSavePayload).
// M-488 (05/12/2026): a unidade das medidas e o Peso Líquido saíram do cadastro (sempre cm; o líquido
// é o Peso (kg) Real).
// M-124 (28/11/2026): cada medida com duas caixas, embaixo do subtítulo "Real | Anúncio":
//  - Real = o campo de sempre (as mesmas colunas do ERP, vindas do Bling; travada no modo Consulta;
//    grava só pelo "Salvar produto"). Só a setinha de número saiu (CSS).
//  - Anúncio = a medida que vai no anúncio, NOVA e opcional, guardada no DaVinci (produto_regras, pelo
//    código sem a tag: dg019.ra e dg019.sp têm a mesma; o kit tem a sua). Branca e digitável também no
//    modo Consulta; grava na hora ao sair da caixa (PUT /api/produto-regras, só a chave dela), só o
//    administrador (os outros veem travada); em branco apaga; o DaVinci recusando (texto que não é
//    número, negativo…), volta ao valor anterior e mostra o motivo. Sem name: nunca vai no "Salvar
//    produto". Nada copia uma na outra e, por enquanto, nada lê o Anúncio.
// M-125: a Real é obrigatória (vazia ou zero = marcada vazia; sem borda vermelha desde a M-141); a Anúncio nunca.
const productMeasures=[['comprimento','length_cm','Comprimento (cm)','comprimento_anuncio_cm','Comprimento anúncio (cm)'],['largura','width_cm','Largura (cm)','largura_anuncio_cm','Largura anúncio (cm)'],['altura','height_cm','Altura (cm)','altura_anuncio_cm','Altura anúncio (cm)'],['peso','gross_weight_kg','Peso (kg)','peso_anuncio_kg','Peso anúncio (kg)']];
const P2_ANUNCIO=Object.fromEntries(productMeasures.map(m=>[m[3],m[4]]));
const measureText=value=>value===null||value===undefined||value===''?'':shiftDecimal(value,0);
// 100 → "100,00"; 0.5 → "0,50"; 1.234 → "1,234"; vazio → "".
const p2Medida=v=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?'':Number(v).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:3,useGrouping:false});
const productAdSaving=new Set();
function productAdState(product,adKey){
 const kept=productRulesData[product.sku],d=kept?.state==='ok'?kept.data:null,loading=!kept||kept.state==='loading',edit=!!d?.pode_editar,name=P2_ANUNCIO[adKey];
 const title=d?`${name}: a medida que vai no anúncio (opcional; a Real continua a do Bling). Vale para o código ${d.sku_base} em todas as tags.${edit?' Em branco apaga.':'\nSó o administrador altera.'}`:(loading?'':'Não consegui ler do DaVinci agora. Feche e abra o produto de novo.');
 return {value:d?p2Medida(d[adKey]):'',title,disabled:!edit,busy:loading||productAdSaving.has(adKey),placeholder:loading?'…':''};
}
function productAdInput(product,adKey){
 const a=productAdState(product,adKey);
 return `<input data-p2-medida-anuncio="${adKey}" inputmode="decimal" autocomplete="off" maxlength="20" aria-label="${esc(P2_ANUNCIO[adKey])}" value="${esc(a.value)}" placeholder="${esc(a.placeholder)}" title="${esc(a.title)}"${a.disabled?' disabled':''}${a.busy?' aria-busy="true"':''}>`;
}
// 07/12/2026 (M-595): as medidas deixam de ser obrigatórias: sem " *", sem a marca e sem a dica
// "Obrigatório." na caixa Real (continuam aceitas, gravadas e usadas como antes).
function productMeasureCells(product){
 if(product.kind==='service')return {};
 const d=product.details||{};
 return Object.fromEntries(productMeasures.map(([campo,name,label,adKey])=>{
  const text=measureText(d[name]);
  const real=product.kind==='kit'?`<span class="p2-medida-caixa" data-p2-medida-real><input name="${name}" type="text" readonly value="${esc(p2StructureMeasure(d[name]))}" aria-label="${esc(label)} · Real"></span>`:`<span class="p2-medida-caixa" data-p2-medida-real><input name="${name}" type="number" min="0" step="any" value="${esc(text)}" aria-label="${esc(label)} · Real"></span>`;
  return [campo,`<label>${label}<span class="p2-medida-sub" aria-hidden="true"><span>Real</span><span>Anúncio</span></span><span class="p2-medida-par">${real}<span class="p2-medida-caixa">${productAdInput(product,adKey)}</span></span></label>`];
 }));
}
// Põe nas caixas Anúncio o que o DaVinci tem agora, sem redesenhar a medida (a Real pode ter algo
// digitado e ainda não salvo). A caixa em que a pessoa está digitando (ou que está gravando) não muda,
// a não ser a que acabou de gravar (`campo`).
function refreshProductAdInputs(campo=''){
 const form=document.getElementById('product-edit-form'),product=state?.products?.find(p=>p.sku===editingProduct);
 if(!form||!product)return;
 for(const input of form.querySelectorAll('[data-p2-medida-anuncio]')){
  const adKey=input.dataset.p2MedidaAnuncio;if(!P2_ANUNCIO[adKey])continue;
  const a=productAdState(product,adKey);
  if(adKey===campo||(document.activeElement!==input&&!productAdSaving.has(adKey)))input.value=a.value;
  input.disabled=a.disabled;input.title=a.title;input.placeholder=a.placeholder;
  if(a.busy)input.setAttribute('aria-busy','true');else input.removeAttribute('aria-busy');
 }
}
function saveProductAd(input){
 const sku=editingProduct,kept=productRulesData[sku],campo=input.dataset.p2MedidaAnuncio,nome=P2_ANUNCIO[campo];
 if(!nome||kept?.state!=='ok'||!kept.data.pode_editar||productAdSaving.has(campo))return;
 const antes=kept.data[campo]??null,typed=input.value.trim(),n=Number(p2Decimal(typed));
 if(!typed&&antes===null){input.value='';return;}
 if(typed&&antes!==null&&Number.isFinite(n)&&n===Number(antes)){input.value=p2Medida(antes);return;}
 productAdSaving.add(campo);input.setAttribute('aria-busy','true');
 rulesRequest('PUT',rulesUrl(sku),{[campo]:typed||null})
  // M-229: gravou = a lista relê o DaVinci ao voltar (coluna e filtro Dimensões › Anúncio).
  .then(data=>{productRulesData[sku]={state:'ok',data};productRulesChanged=true;const v=data[campo];message(v===null||v===undefined?`${nome} de ${data.sku_base} em branco.`:`${nome} de ${data.sku_base}: ${p2Medida(v)}.`);})
  .catch(e=>message(e.message,true))
  .finally(()=>{productAdSaving.delete(campo);if(editingProduct===sku)refreshProductAdInputs(campo);});
}
document.addEventListener('change',e=>{const input=e.target.closest?.('[data-p2-medida-anuncio]');if(input)saveProductAd(input);});
document.addEventListener('keydown',e=>{
 const input=e.target.closest?.('[data-p2-medida-anuncio]');if(!input)return;
 if(e.key==='Enter'){e.preventDefault();input.blur();}
 if(e.key==='Escape'){const d=productRulesData[editingProduct]?.data;if(d&&!productAdSaving.has(input.dataset.p2MedidaAnuncio))input.value=p2Medida(d[input.dataset.p2MedidaAnuncio]);input.blur();}
});
// M-72: Fotos e Embalagem com o mesmo botão, visual e regra das colunas "Fotos" e "Embalagens" da
// Tabela de Preços › Produtos (rotuloFotos, rotuloEmbalagens e classeEtiquetaMidia em
// pages/pricing/[tab].vue). É o mesmo dado: a linha da Tabela de Preços do produto (pricing_id, pelo
// SKU sem a tag), lida da API do DaVinci com o login da pessoa. Dentro do DaVinci (Produtos 2),
// clicar pede à moldura (ErpTelas.vue) que abra a MESMA janela da Tabela de Preços (enviar fotos,
// escolher a pasta do MEGA); a moldura só aceita a mensagem deste quadro e devolve o que mudou, e o
// selo troca na hora. Fora da moldura, ou sem resposta do DaVinci, os selos viram links só para
// leitura que abrem a pasta. Sem linha na Tabela de Preços: os dois apagados, com a dica.
const productMediaKeys=['fotos_url','fotos_path','embalagens_url','embalagens_path','fotos_count','videos_count','embalagens_count','midias_contadas_em'];
const productMediaData={};
const productMediaFrame=()=>document.body.classList.contains('embedded')&&window.parent!==window;
function loadProductMedia(id){
 if(productMediaData[id])return;
 productMediaData[id]={state:'loading'};
 fetch('/api/pricing/mega/products/'+encodeURIComponent(id),{credentials:'same-origin',headers:{Accept:'application/json'}})
  .then(r=>r.ok?r.json():Promise.reject(new Error(String(r.status))))
  .then(data=>{productMediaData[id]=data&&data.id===id?{state:'ok',data}:{state:'erro'};},()=>{productMediaData[id]={state:'erro'};})
  .finally(refreshProductMediaCells);
}
const mediaWithoutFolder=p=>!p.fotos_path&&!p.fotos_url;
function mediaPhotosLabel(p){
 if(mediaWithoutFolder(p))return {text:'+ Adicionar',tone:'vazio'};
 if(p.fotos_count===null||p.fotos_count===undefined)return {text:'Ver pasta',tone:'ver'};
 const f=p.fotos_count,v=p.videos_count??0;
 if(f===0&&v===0)return {text:'Pasta vazia',tone:'ambar'};
 return {text:`${f} ${f===1?'foto':'fotos'}`,sub:v>0?`${v} ${v===1?'vídeo':'vídeos'}`:'',tone:'ok'};
}
function mediaPackagingLabel(p){
 if(!p.embalagens_path)return {text:'+ Adicionar',tone:'vazio'};
 const n=p.embalagens_count;
 if(n===null||n===undefined)return {text:'Ver pasta',tone:'ver'};
 if(n===0)return {text:'Pasta vazia',tone:'ambar'};
 return {text:`${n} ${n===1?'arquivo':'arquivos'}`,tone:'ok'};
}
// M-142: o produto SEM linha com certificado na família também tem price_table (só os campos do
// certificado, pricing_id "" e line null): "tem linha" = pricing_id (ou, na cópia antiga de antes do
// pricing_id, a line).
const p2TemLinha=t=>!!t&&(!!t.pricing_id||!!t.line);
function productMediaSelo(product,kind){
 const t=product.price_table,photos=kind==='fotos',none='<span class="p2-midia-none">—</span>';
 if(!p2TemLinha(t))return `<button type="button" class="p2-midia is-vazio" disabled title="Produto sem linha na tela Vendas">+ Adicionar</button>`;
 const id=t.pricing_id?String(t.pricing_id):'';
 if(id)loadProductMedia(id);
 const media=id?productMediaData[id]:null;
 if(media?.state==='loading')return '<span class="p2-midia is-ver" aria-busy="true">…</span>';
 if(media?.state==='ok'){
  const p=media.data,label=photos?mediaPhotosLabel(p):mediaPackagingLabel(p),text=`<span>${esc(label.text)}</span>${label.sub?`<span class="p2-midia-sub">${esc(label.sub)}</span>`:''}`;
  if(photos&&media.sending)return '<span class="p2-midia is-enviando">Enviando…</span>';
  if((photos?mediaWithoutFolder(p):!p.embalagens_path)&&!p.pode_editar)return none;
  if(productMediaFrame()){
   const title=photos?(p.fotos_path?`Pasta no MEGA: ${p.fotos_path}`:mediaWithoutFolder(p)?'Enviar as primeiras fotos ou escolher uma pasta do MEGA':'Abrir as fotos deste produto'):(p.embalagens_path?`Pasta no MEGA: ${p.embalagens_path}`:'Enviar fotos da caixa, PDF da arte etc.');
   return `<button type="button" class="p2-midia is-${label.tone}" data-p2-midia="${photos?'fotos':'embalagens'}" data-pricing-id="${esc(id)}" title="${esc(title)}">${text}</button>`;
  }
  const url=safeFolderUrl(photos?p.fotos_url:p.embalagens_url);
  return url&&label.tone!=='vazio'?`<a class="p2-midia is-${label.tone}" href="${esc(url)}" target="_blank" rel="noopener noreferrer" title="Abrir a pasta">${text}</a>`:none;
 }
 const url=safeFolderUrl(photos?t.photos_url:t.packaging_url);
 return url?`<a class="p2-midia is-ver" href="${esc(url)}" target="_blank" rel="noopener noreferrer" title="Abrir a pasta">Ver pasta</a>`:none;
}
const safeFolderUrl=value=>/^https:\/\//.test(String(value||'').trim())?String(value).trim():'';
// M-126 (28/11/2026): "Fotos medidas" (na linha do título DIMENSÕES) e "Fotos salvado" (depois de
// Embalagem) são POR PRODUTO, pelo código sem a tag (dg115.ci e dg115.sp dividem as mesmas fotos), e
// não da linha da Tabela de Preços: aparecem em todos os produtos, também sem linha, e funcionam no
// modo Consulta (rotas do DaVinci, /api/produto-midias, com o login da pessoa; uma chamada ao abrir o
// produto traz os dois). O selo é o MESMO do quadro Fotos (mediaPhotosLabel): "+ Adicionar", "Ver
// pasta", "Pasta vazia", "2 fotos". Dentro do DaVinci, clicar pede à moldura a mesma janela de envio
// do quadro Fotos, aberta pelo código e pelo quadro (erp-abrir-midias com sku + quadro); o que ela
// muda volta (erp-midias-produto) e o selo troca na hora. Quem não tem permissão de editar a Tabela de
// Preços e não há pasta: "—"; sem permissão de ver, ou sem resposta do DaVinci: "—". Fora da moldura
// (o ERP aberto direto em /erp): link que abre a pasta (https), ou "—". Os quadros Fotos e Embalagem
// não mudam.
const P2_QUADROS={medidas:'Fotos medidas',salvado:'Fotos salvado'};
const productQuadroKeys=['fotos_url','fotos_path','fotos_count','videos_count','midias_contadas_em','pasta_destino'];
const productQuadrosData={};
function loadProductQuadros(sku){
 if(productQuadrosData[sku])return;
 productQuadrosData[sku]={state:'loading',sending:{}};
 fetch('/api/produto-midias/'+encodeURIComponent(sku),{credentials:'same-origin',headers:{Accept:'application/json'}})
  .then(r=>r.ok?r.json():Promise.reject(new Error(String(r.status))))
  .then(data=>{const ok=data&&data.sku_base&&data.quadros&&typeof data.quadros==='object';productQuadrosData[sku]=ok?{state:'ok',data,sending:{}}:{state:'erro',sending:{}};},()=>{productQuadrosData[sku]={state:'erro',sending:{}};})
  .finally(refreshProductMediaCells);
}
function productQuadroSelo(product,quadro){
 const sku=product.sku,none='<span class="p2-midia-none">—</span>';
 loadProductQuadros(sku);
 const kept=productQuadrosData[sku];
 if(kept.state==='loading')return '<span class="p2-midia is-ver" aria-busy="true">…</span>';
 const d=kept.state==='ok'?kept.data:null,p=d&&Object.hasOwn(d.quadros,quadro)?d.quadros[quadro]:null;
 if(!p||typeof p!=='object')return none;
 if(kept.sending[quadro])return '<span class="p2-midia is-enviando">Enviando…</span>';
 const label=mediaPhotosLabel(p),text=`<span>${esc(label.text)}</span>${label.sub?`<span class="p2-midia-sub">${esc(label.sub)}</span>`:''}`;
 if(mediaWithoutFolder(p)&&!d.pode_editar)return none;
 if(productMediaFrame()){
  const title=p.fotos_path?`Pasta no MEGA: ${p.fotos_path}`:`${mediaWithoutFolder(p)?'Enviar as primeiras fotos':'Abrir as fotos'} de ${P2_QUADROS[quadro]}. Vale para o código ${d.sku_base} em todas as tags.`;
  return `<button type="button" class="p2-midia is-${label.tone}" data-p2-quadro="${quadro}" data-sku="${esc(sku)}" title="${esc(title)}">${text}</button>`;
 }
 const url=safeFolderUrl(p.fotos_url);
 return url&&label.tone!=='vazio'?`<a class="p2-midia is-${label.tone}" href="${esc(url)}" target="_blank" rel="noopener noreferrer" title="Abrir a pasta">${text}</a>`:none;
}
// M-251 (02/12/2026): "Fotos medidas" saiu da linha do título DIMENSÕES e é a 4ª caixa de Características,
// depois de "Fotos salvado", igual às vizinhas (p2-midia-cell). No serviço continua sem aparecer (vazio:
// a caixa nem entra na aba; Fotos salvado aparece).
const productQuadroMedidas=product=>product.kind==='service'?'':`<label class="p2-midia-cell">Fotos medidas${productQuadroSelo(product,'medidas')}</label>`;
// M-454 (04/12/2026): "Vídeos medidas", a 5ª caixa: o link do vídeo (videos_medidas_url das regras do produto, pelo
// código sem a tag; funciona no modo Consulta). Todos abrem pelo "Ver vídeo"; só o administrador põe e troca, numa
// caixa de texto no lugar do selo: Enter grava (vazia apaga), Esc ou clique fora desiste. Sem https:// não abre.
// for="": sem ele, o clique no rótulo e o mouse em cima do "Ver vídeo" valeriam para o "Trocar".
const productVideoLink=sku=>String(productRulesData[sku]?.data?.videos_medidas_url??'').trim();
function productVideoMedidas(product){
 if(product.kind==='service')return '';
 const {d,busy}=productMenuInfo(product),url=productVideoLink(product.sku),edit=!!d?.pode_editar&&Object.hasOwn(d,'videos_medidas_url');
 if(edit&&!url)return '<label class="p2-midia-cell">Vídeos medidas<button type="button" class="p2-midia is-vazio" data-p2-video-abrir title="Colar o link do vídeo">+ Adicionar</button></label>';
 const selo=busy?'<span class="p2-midia is-ver" aria-busy="true">…</span>':/^https:\/\//i.test(url)?`<a class="p2-midia is-ok" href="${esc(url)}" target="_blank" rel="noopener noreferrer" title="${esc(url)}">Ver vídeo</a>`:'<span class="p2-midia-none">—</span>';
 return `<label class="p2-midia-cell" for="">Vídeos medidas${url?`<span class="p2-video">${selo}${edit?'<button type="button" class="p2-envio-link" data-p2-video-abrir>Trocar</button>':''}</span>`:selo}</label>`;
}
function productMediaCells(product){
 return {fotos:`<label class="p2-midia-cell">Fotos${productMediaSelo(product,'fotos')}</label>`,embalagem:`<label class="p2-midia-cell">Embalagem${productMediaSelo(product,'embalagens')}</label>`,fotos_salvado:`<label class="p2-midia-cell">Fotos salvado${productQuadroSelo(product,'salvado')}</label>`,fotos_medidas:productQuadroMedidas(product),videos_medidas:productVideoMedidas(product)};
}
// A caixa de texto aberta (Vídeos medidas) fica como está: com o digitado, o cursor e o foco.
function refreshProductMediaCells(campos=['fotos','embalagem','fotos_salvado','fotos_medidas','videos_medidas']){
 const form=document.getElementById('product-edit-form'),product=state?.products?.find(p=>p.sku===editingProduct);
 if(!form||!product)return;
 const cells=productMediaCells(product);
 for(const campo of campos){const box=form.querySelector(`[data-campo=${campo}]`);if(box&&!box.querySelector('[data-p2-video]'))box.innerHTML=cells[campo];}
}
// Só a caixa do vídeo: refazer as vizinhas no meio de um clique nelas perderia o clique.
function productVideoClose(input){input.remove();refreshProductMediaCells(['videos_medidas']);}
// Todo desenho da tela (render, app.js) refaz o cadastro: a caixa aberta volta a mesma, com o digitado e o foco. Com o
// cadastro se abrindo de novo ("Abrindo…"), espera por ele; não volta em outro produto nem se já gravou (productVideoClose).
let productVideoOpen=null;
function productVideoTake(){
 const input=productForm()?.querySelector('[data-p2-video]');
 if(input)productVideoOpen={sku:editingProduct,input,label:input.closest('label'),focus:document.activeElement===input};
}
function productVideoPut(){
 const open=productVideoOpen,box=productForm()?.querySelector('[data-campo=videos_medidas]');
 if(!open||open.sku!==editingProduct||!open.label.contains(open.input)){productVideoOpen=null;return;}
 if(!box)return;
 productVideoOpen=null;box.replaceChildren(open.label);if(open.focus)open.input.focus();
}
document.addEventListener('click',e=>{
 const abrir=e.target.closest?.('[data-p2-video-abrir]');if(!abrir)return;
 e.preventDefault();
 // Sem limite de letras: um link cortado ao colar seria gravado quebrado (o DaVinci recusa o longo demais).
 const box=abrir.closest('[data-campo]');box.innerHTML=`<label class="p2-midia-cell p2-regra" for="">Vídeos medidas<input data-p2-video autocomplete="off" spellcheck="false" aria-label="Vídeos medidas" value="${esc(productVideoLink(editingProduct))}"></label>`;
 const input=box.querySelector('input');input.focus();input.select();
});
// O clique fora. O timer deixa o foco assentar: trocar de janela para copiar o link não tira a caixa do foco.
document.addEventListener('focusout',e=>{
 const input=e.target.closest?.('[data-p2-video]');
 if(input)setTimeout(()=>{if(input.isConnected&&!input.readOnly&&document.activeElement!==input)productVideoClose(input);});
});
document.addEventListener('keydown',e=>{
 const input=e.target.closest?.('[data-p2-video]');if(!input)return;
 if(e.key==='Enter'){e.preventDefault();saveProductVideo(input);}
 if(e.key==='Escape'&&!input.readOnly)productVideoClose(input);
});
// Gravando, a caixa fica travada (readOnly): nem o 2º Enter nem o clique fora fazem nada. Recusado, continua
// aberta com o texto e o foco (sem tirar a pessoa do campo em que ela já estiver digitando).
function saveProductVideo(input){
 const sku=editingProduct,typed=input.value.trim();
 if(input.readOnly)return;
 if(typed===productVideoLink(sku)){productVideoClose(input);return;}
 input.readOnly=true;input.setAttribute('aria-busy','true');
 rulesRequest('PUT',rulesUrl(sku),{videos_medidas_url:typed||null})
  .then(data=>{productRulesData[sku]={state:'ok',data};productRulesChanged=true;message(`Vídeos medidas de ${data.sku_base}: link ${data.videos_medidas_url?'gravado':'apagado'}.`);productVideoClose(input);})
  .catch(e=>{message(e.message,true);input.readOnly=false;input.removeAttribute('aria-busy');if(!document.activeElement?.matches(':read-write'))input.focus();});
}
document.addEventListener('click',e=>{
 const selo=e.target.closest?.('[data-p2-quadro]');if(!selo)return;
 e.preventDefault();if(!productMediaFrame()||!Object.hasOwn(P2_QUADROS,selo.dataset.p2Quadro))return;
 window.parent.postMessage({tipo:'erp-abrir-midias',sku:selo.dataset.sku,quadro:selo.dataset.p2Quadro},location.origin);
});
// O que a janela da moldura mudou num destes quadros (envio, recontagem): só da própria moldura.
window.addEventListener('message',e=>{
 if(e.origin!==location.origin||window.parent===window||e.source!==window.parent)return;
 const m=e.data||{};
 if((m.tipo!=='erp-midias-produto'&&m.tipo!=='erp-midias-produto-enviando')||!Object.hasOwn(P2_QUADROS,String(m.quadro))||!m.sku_base)return;
 let mudou=false;
 for(const kept of Object.values(productQuadrosData)){
  const q=kept.state==='ok'&&kept.data.sku_base===m.sku_base?kept.data.quadros[m.quadro]:null;
  if(!q||typeof q!=='object')continue;
  if(m.tipo==='erp-midias-produto'){if(!m.campos||typeof m.campos!=='object')continue;for(const k of productQuadroKeys)if(k in m.campos)q[k]=m.campos[k];}
  else kept.sending[m.quadro]=!!m.ativo;
  mudou=true;
 }
 if(mudou)refreshProductMediaCells();
});
document.addEventListener('click',e=>{
 const selo=e.target.closest('[data-p2-midia]');if(!selo)return;
 e.preventDefault();if(!productMediaFrame())return;
 window.parent.postMessage({tipo:'erp-abrir-midias',pricing_id:selo.dataset.pricingId,aba:selo.dataset.p2Midia},location.origin);
});
// O que a janela da moldura mudou (envio, recontagem, troca de pasta): só da própria moldura.
window.addEventListener('message',e=>{
 if(e.origin!==location.origin||window.parent===window||e.source!==window.parent)return;
 const m=e.data||{},kept=productMediaData[String(m.pricing_id||'')];
 if(!kept||kept.state!=='ok')return;
 if(m.tipo==='erp-midias'&&m.campos&&typeof m.campos==='object'){for(const k of productMediaKeys)if(k in m.campos)kept.data[k]=m.campos[k];}
 else if(m.tipo==='erp-midias-enviando')kept.sending=!!m.ativo;
 else return;
 refreshProductMediaCells();
});
// M-74 (26/11/2026): Condição especial (desde a M-123, "Condição de venda") e DUIMP padrão no grupo
// VENDA (a Margem mín (%) saiu da tela na M-122). São do PRODUTO e moram no DaVinci
// (/api/produto-regras, com o login da pessoa; rota do DaVinci, então funcionam no modo Consulta).
// Valem para o código sem a tag (dg019 = dg019.ra, dg019.sp…); o kit tem os seus. DUIMP em branco =
// usa a da categoria de venda (segmento): o valor herdado aparece em cinza. Só o administrador grava
// (o servidor devolve pode_editar). Nada disto vai no "Salvar produto" (sem name).
const productRulesData={};
// M-73: o endereço leva a linha da Tabela de Preços (pricing_id) e a categoria do produto no ERP: o
// DaVinci devolve com elas o Centro de custo herdado (o departamento) e a categoria de venda da linha.
function rulesQuery(sku){
 const product=state?.products?.find(p=>p.sku===sku),q=new URLSearchParams();
 const linha=product?.price_table?.pricing_id,categoria=product?productCategoryName(product):'';
 if(linha)q.set('linha',String(linha));
 if(categoria)q.set('categoria',categoria);
 const text=q.toString();return text?'?'+text:'';
}
const rulesUrl=(sku,rest='')=>'/api/produto-regras/'+encodeURIComponent(sku)+rest+rulesQuery(sku);
function loadProductRules(sku,force=false){
 if(productRulesData[sku]&&!force)return;
 if(!productRulesData[sku])productRulesData[sku]={state:'loading'};
 fetch(rulesUrl(sku),{credentials:'same-origin',headers:{Accept:'application/json'}})
  .then(r=>r.ok?r.json():Promise.reject(new Error(String(r.status))))
  .then(data=>{productRulesData[sku]=data&&data.sku_base?{state:'ok',data}:{state:'erro'};},()=>{if(productRulesData[sku]?.state!=='ok')productRulesData[sku]={state:'erro'};})
  .finally(()=>{refreshProductRulesCells();refreshProductMenuCells();refreshProductConditions();refreshProductMediaCells(['videos_medidas']);});
}
// 0,125 → "12,5"; vazio → "".
const rulePct=frac=>frac===null||frac===undefined||frac===''?'':String(Math.round(Number(frac)*10000)/100).replace('.',',');
const ruleDate=iso=>{const [y,m,d]=String(iso||'').split('-');return d?`${d}/${m}/${y}`:'';};
// M-277 (item 4): com a chave "Produto primeiro" do faturador ligada, o cinza da DUIMP padrão é o que a nota
// usa com a caixa em branco e pode vir da Importação ou das peças (duimp_herdada_origem do GET: Segmento,
// Importação ou Peças; com a "Kit pelas peças", M-284, o kit com as DUIMPs das peças separadas por ", "). A dica
// e o aviso de "em branco" dizem de onde vem, pela regra em vigor: "a da Importação", "a das peças" ou, quando
// o cinza é do segmento ou o DaVinci não diz de onde vem (chaves desligadas, ou DaVinci de antes), "a da
// categoria de venda", como sempre. Outra origem: só que vai na nota (sem dizer de onde).
// M-518 (06/12/2026): "a da Importação" virou "a da Compras".
const P2_DUIMP_DE={'Importação':'a da Compras','Peças':'a das peças'};
const p2DuimpDe=d=>!d?.duimp_herdada||!d.duimp_herdada_origem||d.duimp_herdada_origem==='Segmento'?'a da categoria de venda':P2_DUIMP_DE[d.duimp_herdada_origem]||'';
function productRulesCells(product){
 const sku=product.sku;loadProductRules(sku);
 const kept=productRulesData[sku],ok=kept?.state==='ok',d=ok?kept.data:null,edit=!!d?.pode_editar;
 const off=!edit?' disabled':'',busy=kept?.state==='loading';
 const naoLeu='Não consegui ler do DaVinci agora. Feche e abra o produto de novo.',todas=d?`Vale para o código ${d.sku_base} em todas as tags.`:'',so=d&&!edit?'\nSó o administrador altera.':'';
 // M-276: a DUIMP padrão em 1 coluna corta o texto; a dica começa pelo texto inteiro (o guardado ou o
 // cinza) e depois vem a de sempre.
 const duimpTexto=d?String(d.duimp_padrao||d.duimp_herdada||''):'';
 const duimpTitle=!d?(busy?'':naoLeu):`${duimpTexto?`${duimpTexto}\n`:''}${d.duimp_herdada?`Em branco, vai na nota${p2DuimpDe(d)?` ${p2DuimpDe(d)}`:''}: ${d.duimp_herdada}`:'Em branco, a nota não leva DUIMP padrão.'}${d.duimp_importacao?`\nEste produto tem DUIMP na Importação, que vai na nota no lugar desta: ${d.duimp_importacao}`:''}\n${todas}${so}`;
 const resumo=d?d.condicao_resumo:(busy?'…':'—');
 // M-125: DUIMP padrão obrigatória; a herdada da categoria de venda (em cinza) conta como preenchida.
 // 07/12/2026 (M-600): só no Simples; no Composto, sem " *" e sem a marca (a herdada das peças continua em cinza).
 const obrigatorio=p2FiscalObrigatorio(product)&&!p2Insumos(product.sku);
 const duimpMarca=d&&obrigatorio?`${p2Marca(!d.duimp_padrao&&!d.duimp_herdada)}${d.duimp_herdada?' data-p2-herdado="1"':''}`:'';
 return {
  condicao_especial:`<label class="p2-regra">Condição de venda<button type="button" class="p2-regra-botao${resumo==='—'?' is-vazio':''}" data-p2-condicao title="${esc(d?`${edit?'Clique para ver, incluir ou remover':'Clique para ver'} a condição de venda deste produto.\n${todas}`:busy?'':naoLeu)}"${d?'':' disabled'}>${esc(resumo)}</button></label>`,
  ncm:productNcmInput(product),
  duimp_padrao:`<label class="p2-regra">DUIMP padrão${obrigatorio?' *':''}<input data-p2-regra="duimp_padrao" maxlength="75" autocomplete="off" value="${esc(d?.duimp_padrao||'')}" placeholder="${esc(d?d.duimp_herdada||'':busy?'…':'')}" title="${esc(duimpTitle)}"${off}${busy?' aria-busy="true"':''}${duimpMarca}></label>`,
 };
}
function refreshProductRulesCells(){
 const form=document.getElementById('product-edit-form'),product=state?.products?.find(p=>p.sku===editingProduct);
 if(!form||!product)return;
 const cells=productRulesCells(product);
 for(const campo of ['condicao_especial','duimp_padrao']){const box=form.querySelector(`[data-campo=${campo}]`);if(box)box.innerHTML=cells[campo];}
 refreshProductNcmCell();refreshProductSwitchCells();
 refreshProductAdInputs();refreshProductReferenceCells();
}
// M-276 (02/12/2026): NCM no grupo VENDA, entre Condição de venda e DUIMP padrão. É do PRODUTO e mora no
// DaVinci, como a DUIMP padrão (GET/PUT /api/produto-regras, chave ncm: os 8 algarismos ou null), pelo
// código sem a tag (dg053.ci = dg053.sp); o kit tem o seu (não herda das peças). Caixa de texto igual às
// vizinhas, digitável também no modo Consulta (classe p2-regra), sem name (fora do "Salvar produto") e sem
// deixar o cadastro "sujo" (productChanges não o lê). Mostra 8517.13.00. Vazia: em cinza (placeholder) o NCM do
// cadastro fiscal que a tela já carrega (tax.data.ncm, com 8 números), no mesmo formato; sem ele, em branco.
// O cinza só informa: sair sem digitar não grava; digitar igual a ele grava. Grava ao sair da caixa ou com
// Enter (PUT só com ncm, só quando mudou: pontos não contam); Esc desfaz; em branco manda null (o cinza
// volta). A tela confere antes, com a regra do DaVinci (p2NcmLimpo): sem 8 números, ou tudo zero, não
// envia, a caixa volta ao que era e o aviso sai em vermelho. Trava (cinza) como a DUIMP padrão: quem não é
// administrador, carregando ou sem ler do DaVinci; DaVinci de antes (GET sem a chave ncm): travada, sem
// erro. O cadastro fiscal do ERP (tax_ncm, product.tax.save) não muda. Nada disto vai na lista.
// M-533 (06/12/2026): o NCM e a DUIMP padrão moram na aba Fiscal (productFiscal), com tudo isto igual.
const P2_NCM_INVALIDO='NCM inválido: use os 8 números, com ou sem pontos (ex.: 8517.13.00). Nada foi gravado.';
const productNcmSaving=new Set();
const p2NcmDigitos=v=>String(v??'').replace(/[.\s-]+/g,'');
// "85171300" → "8517.13.00"; o que não tem 8 algarismos fica como veio.
const p2NcmTexto=v=>{const t=String(v??'');return /^[0-9]{8}$/.test(t)?`${t.slice(0,4)}.${t.slice(4,6)}.${t.slice(6)}`:t;};
// A conta do DaVinci: tira pontos, espaços e hífens; têm de sobrar 8 algarismos, não todos zero. →
// {ncm} (os 8 algarismos; null = em branco) ou {erro} (a mensagem da tela).
function p2NcmLimpo(text){
 const t=p2NcmDigitos(text);if(!t)return {ncm:null};
 return /^[0-9]{8}$/.test(t)&&!/^0+$/.test(t)?{ncm:t}:{erro:P2_NCM_INVALIDO};
}
// O NCM do cadastro fiscal deste produto no ERP (só para o cinza): só quando tem 8 números.
function p2NcmFiscal(product){const t=p2NcmDigitos(product?.tax?.data?.ncm);return /^[0-9]{8}$/.test(t)?t:'';}
// 07/12/2026 (M-595): NCM obrigatório — "NCM *" e a marca data-p2-obrigatorio, sem dica nova. O NCM fiscal
// do ERP (o cinza) conta como preenchido (data-p2-herdado, como a DUIMP herdada). Sem ler do DaVinci
// (carregando, fora ou o DaVinci de antes, sem a chave ncm): sem marca.
function productNcmState(product){
 const kept=productRulesData[product.sku],d=kept?.state==='ok'?kept.data:null,busy=!kept||kept.state==='loading';
 if(!d)return {value:'',placeholder:busy?'…':'',titulo:busy?'':P2_NAO_LEU,disabled:true,busy,marca:null};
 if(!Object.hasOwn(d,'ncm'))return {value:'',placeholder:'',titulo:'',disabled:true,busy:false,marca:null};
 const value=d.ncm===null||d.ncm===undefined?'':p2NcmTexto(p2NcmDigitos(d.ncm)),fiscal=p2NcmFiscal(product),edit=!!d.pode_editar;
 const como=value?'Guardado neste produto. Em branco apaga.':fiscal?'Em cinza, o NCM do cadastro fiscal (só informa).':'Nada digitado.';
 const titulo=`${como} O digitado vale para o código ${d.sku_base} em todas as tags. A nota só usa este NCM nos faturadores liberados para isso.${edit?'':'\nSó o administrador altera.'}`;
 return {value,placeholder:fiscal?p2NcmTexto(fiscal):'',titulo,disabled:!edit,busy:productNcmSaving.has(product.sku),marca:!value&&!fiscal,herdado:!!fiscal};
}
// 07/12/2026 (M-600): no Composto, "NCM" sem " *" e sem a marca (o cinza do NCM fiscal do ERP continua).
function productNcmInput(product){
 const n=productNcmState(product),title=n.titulo?` title="${esc(n.titulo)}"`:'',obrigatorio=p2FiscalObrigatorio(product);
 const marca=obrigatorio?`${p2Marca(n.marca)}${n.herdado?' data-p2-herdado="1"':''}`:'';
 return `<label class="p2-regra"${title}>NCM${obrigatorio?' *':''}<input data-p2-ncm maxlength="20" autocomplete="off" aria-label="NCM" value="${esc(n.value)}" placeholder="${esc(n.placeholder)}"${title}${n.disabled?' disabled':''}${n.busy?' aria-busy="true"':''}${marca}></label>`;
}
// Põe na caixa do NCM o que o DaVinci tem agora; a caixa em que a pessoa está digitando (ou que está
// gravando) não muda, a não ser logo depois de gravar (`gravou`). Só ela: gravar o NCM não redesenha a
// DUIMP padrão nem a Condição de venda.
function refreshProductNcmCell(gravou=false){
 const form=document.getElementById('product-edit-form'),product=state?.products?.find(p=>p.sku===editingProduct);
 const box=form?.querySelector('[data-campo=ncm]');if(!box||!product)return;
 if(!gravou&&(productNcmSaving.has(product.sku)||document.activeElement===box.querySelector('[data-p2-ncm]')))return;
 box.innerHTML=productNcmInput(product);
}
function saveProductNcm(input){
 const sku=editingProduct,kept=productRulesData[sku];
 if(kept?.state!=='ok'||!kept.data.pode_editar||!Object.hasOwn(kept.data,'ncm')||productNcmSaving.has(sku))return;
 const d=kept.data,guardado=d.ncm===null||d.ncm===undefined?null:p2NcmDigitos(d.ncm),antes=p2NcmTexto(guardado??''),limpo=p2NcmLimpo(input.value);
 // M-595: a caixa voltou ao que era: a marca do obrigatório também.
 if(limpo.erro){input.value=antes;p2Remarcar(input);productAutoFails++;message(limpo.erro,true);return;}
 if(limpo.ncm===guardado){input.value=antes;p2Remarcar(input);return;}
 productNcmSaving.add(sku);input.setAttribute('aria-busy','true');
 rulesRequest('PUT',rulesUrl(sku),{ncm:limpo.ncm})
  .then(data=>{productRulesData[sku]={state:'ok',data};productRulesChanged=true;const v=Object.hasOwn(data,'ncm')?data.ncm:limpo.ncm;message(v?`NCM de ${data.sku_base}: ${p2NcmTexto(p2NcmDigitos(v))}.`:`NCM de ${data.sku_base} apagado.`);})
  .catch(e=>message(e.message,true))
  .finally(()=>{productNcmSaving.delete(sku);if(editingProduct===sku)refreshProductNcmCell(true);});
}
document.addEventListener('change',e=>{const input=e.target.closest?.('[data-p2-ncm]');if(input)saveProductNcm(input);});
document.addEventListener('keydown',e=>{
 const input=e.target.closest?.('[data-p2-ncm]');if(!input)return;
 if(e.key==='Enter'){e.preventDefault();input.blur();}
 if(e.key==='Escape'){const d=productRulesData[editingProduct]?.data;if(d&&!productNcmSaving.has(editingProduct)){input.value=p2NcmTexto(d.ncm===null||d.ncm===undefined?'':p2NcmDigitos(d.ncm));p2Remarcar(input);}input.blur();}
});
// M-362 (03/12/2026): o Fechar espera as gravações do campo que grava sozinho e, se alguma falhou, fica (productClose).
const productAutoPending=new Set();
let productAutoFails=0;
function productAuto(sent){
 productAutoPending.add(sent);
 sent.catch(()=>{productAutoFails++;}).finally(()=>productAutoPending.delete(sent));
 return sent;
}
function rulesRequest(method,url,body){const sent=rulesSend(method,url,body);return method==='GET'?sent:productAuto(sent);}
async function rulesSend(method,url,body){
 const r=await fetch(url,{method,credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
 const data=r.status===204?null:await r.json().catch(()=>null);
 if(!r.ok)throw new Error(p2RefusalText(data)||(r.status===403?'Só o administrador altera este campo.':'Não consegui gravar no DaVinci agora. Tente de novo.'));
 return data;
}
// O motivo que o DaVinci deu, como ele deu (as rotas usam detail.message ou detail.mensagem).
function p2RefusalText(data){
 const d=data?.detail;
 if(typeof d==='string'&&d)return d;
 for(const k of ['message','mensagem'])if(typeof d?.[k]==='string'&&d[k])return d[k];
 return p2RefusalCodes[d?.code]||'';
}
// Recusas da rota da coluna "Tabela" (PATCH /api/pricing/products) que vêm só com o código.
const p2RefusalCodes={invalid_segment:'Esta categoria de venda não existe mais neste departamento da tela Vendas.',product_not_found:'A linha da tela Vendas deste produto não existe mais.'};
// Só a DUIMP padrão grava por aqui. A Margem mín saiu da tela (M-122): a tela não manda margem_min, e
// sem a chave o DaVinci mantém o valor guardado.
function saveProductRule(input){
 const sku=editingProduct,kept=productRulesData[sku];
 if(kept?.state!=='ok'||!kept.data.pode_editar)return;
 const campo=input.dataset.p2Regra,typed=input.value.trim(),d=kept.data;
 if(campo!=='duimp_padrao')return;
 if(typed===(d.duimp_padrao||''))return;
 if(typed.includes('|')){productAutoFails++;message('A DUIMP padrão não pode ter "|" (ele separa as linhas da etiqueta).',true);input.value=d.duimp_padrao||'';return;}
 const value=typed||null;
 input.setAttribute('aria-busy','true');
 rulesRequest('PUT',rulesUrl(sku),{duimp_padrao:value})
  .then(data=>{productRulesData[sku]={state:'ok',data};productRulesChanged=true;message(value===null?`DUIMP padrão de ${data.sku_base} em branco: volta a usar ${p2DuimpDe(data)||'a que está em cinza'}.`:`DUIMP padrão de ${data.sku_base} gravada.`);})
  .catch(e=>message(e.message,true))
  .finally(refreshProductRulesCells);
}
document.addEventListener('change',e=>{const input=e.target.closest?.('[data-p2-regra]');if(input)saveProductRule(input);});
document.addEventListener('keydown',e=>{
 const input=e.target.closest?.('[data-p2-regra]');if(!input)return;
 if(e.key==='Enter'){e.preventDefault();input.blur();}
 if(e.key==='Escape'){const d=productRulesData[editingProduct]?.data;if(d)input.value=d.duimp_padrao||'';input.blur();}
});
// A janela da Condição de venda (ex-"Condição especial", M-123): no padrão da de Cadastros › Segmentos
// (período e margem mínima especial), só para este produto. Quem não é administrador só vê as vigentes.
function productConditionsHtml(d){
 const vig=d.condicoes.filter(c=>c.vigente),edit=d.pode_editar;
 return `<h2>Condição de venda · ${esc(d.sku_base)}</h2><p class="source-line">Pedidos deste produto (o código ${esc(d.sku_base)} em todas as tags) feitos no período não ficam travados por margem baixa na Margem, nem pelo robô. Sem margem, aprova qualquer margem; com margem (ex.: 5), aprova enquanto a margem do pedido for maior ou igual a 5%.</p><p class="p2-condicao-msg" data-p2-condicao-msg role="status" hidden></p>${edit?`<div class="p2-condicao-form"><label>De (data do pedido)<input type="date" name="p2_condicao_de"></label><label>Até (data do pedido)<input type="date" name="p2_condicao_ate"></label><label>Margem mínima especial (%) — opcional<input name="p2_condicao_piso" inputmode="decimal" autocomplete="off" placeholder="ex.: 5"></label><button type="button" data-p2-condicao-add>Adicionar condição</button></div>`:''}<h3>${vig.length} ${vig.length===1?'condição vigente':'condições vigentes'}</h3>${vig.length?`<ul class="p2-condicao-lista">${vig.map(c=>`<li><span>${ruleDate(c.pedido_de)} até ${ruleDate(c.pedido_ate)} · ${c.piso===null?'aprova qualquer margem':`margem mínima ${rulePct(c.piso)}%`}</span>${edit?`<button type="button" class="secondary" data-p2-condicao-del="${esc(c.id)}">Remover</button>`:''}</li>`).join('')}</ul>`:'<p class="source-line">Nenhuma condição de venda vigente.</p>'}<div class="form-footer"><button type="button" class="secondary" data-p2-condicao-fechar>Fechar</button></div>`;
}
function openProductConditions(){
 const kept=productRulesData[editingProduct];if(kept?.state!=='ok')return;
 document.getElementById('p2-condicao-dialog')?.remove();
 const dialog=document.createElement('dialog');dialog.id='p2-condicao-dialog';dialog.className='product-supplier-dialog p2-condicao-dialog';
 dialog.setAttribute('role','dialog');dialog.setAttribute('aria-label','Condição de venda do produto');dialog.dataset.sku=editingProduct;
 dialog.innerHTML=productConditionsHtml(kept.data);
 dialog.addEventListener('close',()=>dialog.remove());
 document.body.append(dialog);if(dialog.showModal)dialog.showModal();else dialog.setAttribute('open','');
}
// Relê a janela aberta com o que veio do DaVinci, sem perder o que estava digitado no formulário.
function refreshProductConditions(note='',error=false){
 const dialog=document.getElementById('p2-condicao-dialog'),kept=productRulesData[dialog?.dataset.sku];
 if(!dialog||kept?.state!=='ok')return;
 const typed=Object.fromEntries([...dialog.querySelectorAll('input[name]')].map(i=>[i.name,i.value]));
 dialog.innerHTML=productConditionsHtml(kept.data);
 for(const [name,value] of Object.entries(typed)){const i=dialog.querySelector(`[name=${name}]`);if(i)i.value=value;}
 if(note)conditionsNote(dialog,note,error);
}
function conditionsNote(dialog,text,error){const p=dialog.querySelector('[data-p2-condicao-msg]');if(!p)return;p.textContent=text;p.hidden=false;p.classList.toggle('erro',!!error);}
function addProductCondition(dialog){
 const sku=dialog.dataset.sku,value=name=>dialog.querySelector(`[name=${name}]`).value.trim();
 const de=value('p2_condicao_de'),ate=value('p2_condicao_ate'),piso=value('p2_condicao_piso');
 if(!de||!ate){conditionsNote(dialog,'Preencha De e Até: a condição do produto vale por período.',true);return;}
 if(ate<de){conditionsNote(dialog,'A data final não pode ser antes da inicial.',true);return;}
 let fracao=null;
 if(piso){const n=Number(piso.replace(',','.'));if(!Number.isFinite(n)||n<-100||n>100){conditionsNote(dialog,'Margem inválida: use um número de -100 a 100, ex.: 5.',true);return;}fracao=(n/100).toFixed(4);}
 const button=dialog.querySelector('[data-p2-condicao-add]');if(button)button.disabled=true;
 rulesRequest('POST',rulesUrl(sku,'/condicoes'),{pedido_de:de,pedido_ate:ate,piso:fracao})
  .then(data=>{productRulesData[sku]={state:'ok',data};productRulesChanged=true;refreshProductRulesCells();refreshProductConditions('Condição adicionada.');})
  .catch(e=>{if(button)button.disabled=false;conditionsNote(dialog,e.message,true);});
}
function removeProductCondition(dialog,id){
 const sku=dialog.dataset.sku;
 rulesRequest('DELETE',rulesUrl(sku,'/condicoes/'+encodeURIComponent(id)))
  .then(()=>{productRulesChanged=true;return rulesRequest('GET',rulesUrl(sku));})
  .then(data=>{productRulesData[sku]={state:'ok',data};refreshProductRulesCells();refreshProductConditions('Condição removida.');})
  .catch(e=>conditionsNote(dialog,e.message,true));
}
document.addEventListener('click',e=>{
 if(e.target.closest('[data-p2-condicao]')){e.preventDefault();openProductConditions();return;}
 const dialog=e.target.closest('#p2-condicao-dialog');if(!dialog)return;
 if(e.target.closest('[data-p2-condicao-fechar]')){if(dialog.open&&dialog.close)dialog.close();else dialog.remove();return;}
 if(e.target.closest('[data-p2-condicao-add]')){addProductCondition(dialog);return;}
 const del=e.target.closest('[data-p2-condicao-del]');if(del)removeProductCondition(dialog,del.dataset.p2CondicaoDel);
});
// M-73 (26/11/2026): Centro de custo, Categoria, Categoria de venda e Tag de envio na linha 2 (colunas
// 1 a 4). Cada um é uma caixa branca com o valor e uma setinha; clicar abre um menu com checkbox, um
// item por linha e só um marcado, com as opções lidas NA HORA das rotas do DaVinci e do ERP (nenhuma
// lista fixa: o que for incluído, renomeado ou excluído nos Cadastros aparece ou some aqui).
//  - Centro de custo: Cadastros › Centro de custo (/api/centros-custo). Guardado por produto no DaVinci
//    (PUT /api/produto-regras, centro_custo_id; vale para o código em todas as tags, como a M-74). Em
//    branco = o departamento, calculado: o da linha da Tabela de Preços; sem linha, o da categoria (em
//    cinza). Desmarcar o escolhido volta ao departamento.
//  - Categoria: o tipo "Categoria" de Cadastros › Produtos (/api/produto-cadastros/listas). Troca pela
//    MESMA rota do "Alterar categoria" da Configuração em massa, com um SKU só (liberada no modo
//    Consulta; o ERP guarda o histórico da categoria).
//  - Categoria de venda: a coluna "Tabela" da LINHA da Tabela de Preços do produto (pricing_id). Opções:
//    as ativas do departamento da linha. Troca pela rota da coluna (PATCH /api/pricing/products, o
//    Histórico da Tabela de Preços registra), depois de confirmar: muda a margem/frete (o preço) da
//    linha inteira. Travada quando o Centro de custo do produto não é o departamento da linha, para
//    nunca mudar o departamento da linha daqui. Sem linha: apagada.
//    M-143 (28/11/2026): o caso vem do DaVinci (bloco categoria_venda do GET), com as opções ATIVAS da
//    tabela de contas do centro de custo que vale, em A–Z (o product_type de cada uma não muda), e o
//    texto do alto do menu e da dica (nota):
//     · "produto" (SEM linha): liberada; a escolha fica no produto (PUT categoria_venda_id, na hora,
//       sem confirmação; desmarcar deixa vazio). Não muda preço nenhum.
//     · "linha" (com linha e centro em branco ou do departamento dela): como antes, a linha inteira
//       pelo PATCH, com confirmação.
//     · "linha_outro_centro", "sem_centro", "sem_tabela": travada, com a nota na dica.
//    Trocar o centro de um produto sem linha pode apagar a guardada: a tela mostra o aviso do DaVinci.
//  - Tag de envio: saiu na M-366 (03/12/2026); a aba Envio mostra todas (productEnvio) e trocar a tag é na
//    Configuração.
// Só o administrador troca (pode_editar do DaVinci); os outros veem travado. Funcionam no modo Consulta
// (rotas do DaVinci e a do "Alterar categoria", já liberada). Nada disso vai no "Salvar produto": as
// caixas e os menus não têm name.
// M-107 (27/11/2026): Cor, antes do Formato na linha 1. Caixa do mesmo menu, SEM a seta. As opções são
// as cores de Cadastros › Produtos (tipo Cor), lidas cada vez que o menu abre (GET
// /api/produto-cadastros/cores); uma por produto: marcar outra troca, desmarcar a marcada deixa sem
// cor. Grava na hora no DaVinci (PUT /api/produto-regras, cor_id; a mesma chave sku_base e a mesma
// regra de quem altera a Margem mín), então funciona no modo Consulta. Falhou: a caixa volta ao que
// era e a tela mostra o erro. Nada vem do nome do produto; nada vai ao Bling.
// M-108 (27/11/2026): Formato, antes do Código (SKU): a mesma caixa sem seta, "Simples" ou "Composto"
// (kind kit) marcado, caixinhas desativadas — só informa, não grava nada.
// M-508 (05/12/2026): para o administrador o Formato vira menu, só de Simples para Composto (no Composto a
// opção Simples fica desativada, como antes; quem não é administrador só vê). Ver p2ChooseFormato.
// M-111: o Tipo de estoque da aba Estrutura usa a mesma caixa sem seta, também só informando.
// M-122 (28/11/2026): Condição, no grupo VENDA, no lugar da Margem mín (%) (entre Tag de envio e Custo
// (R$)). A caixa da Cor, sem seta, e o menu de caixinhas (280px) com os nomes do tipo "Condição" de
// Cadastros › Produtos (Avulso, Novo, Salvado…), lidos cada vez que o menu abre (GET
// /api/produto-cadastros/condicoes, em ordem A–Z). Diferente da Cor, o produto pode ter MAIS DE UMA:
// marcar uma não desmarca a outra. Cada clique marca ou desmarca só aquela e grava na hora no DaVinci
// (PUT /api/produto-regras, condicao_marcar / condicao_desmarcar; a mesma chave sku_base da Cor), e o
// menu continua aberto. A caixa mostra as marcadas em ordem A–Z, separadas por vírgula (condicao_nomes);
// nenhuma = "—". Só o administrador marca; funciona no modo Consulta. Não é o `condition` do Bling
// (novo/usado, guardado no produto do ERP) nem a Condição de venda (condicoes/condicao_resumo).
// M-201 (30/11/2026): a Condição passa a ter UM valor só, como a Cor: marcar outra troca (PUT
// condicao_ids com a escolhida); desmarcar a marcada deixa o produto sem condição (PUT
// condicao_desmarcar). Grava na hora e fecha o menu; a caixa mostra o nome ou "—". O produto que ainda
// tem duas (de antes): desmarcar uma deixa a outra; marcar outra troca as duas. O DaVinci recusa mais de
// uma ("Escolha uma condição só."). As opções em A–Z; o menu no padrão (opções 12px, caixinha 16px azul,
// bling-layout.css); a nota perdeu o "Pode marcar mais de uma.".
// M-142 (28/11/2026): Certificado, no grupo CERTIFICADO (entre Modelo e Número). A caixa da Cor, sem
// seta, mostrando só o tipo ("Anatel"; sem certificado "—"), e um menu de caixinhas de escolha única
// com 480px e rolagem: TODAS as certificações de Importação › Certificações, uma linha cada
// ("smartphone 4G — USM003 — Anatel 07197-26-18234"), lidas cada vez que o menu abre (GET
// /api/produto-regras/{sku}/certificacoes), com a nota do DaVinci no alto. Marcar outra troca;
// desmarcar a marcada deixa o código sem certificado ("nenhum", mesmo com um gravado na linha da
// Tabela de Preços). Grava na hora (PUT certificado_id, só o administrador; também no modo Consulta),
// pela família do código (z2813 vale para todas as tags e os kits). A resposta já traz o certificado,
// o Modelo (travado ou não), o Número e a Validade novos. Kit (código com "+"): travado, herdado da
// primeira peça. Não é obrigatório.
// M-204 (01/12/2026): o menu Categoria mostra só as categorias do centro de custo que VALE no produto
// (o escolhido; sem ele, o herdado — comparado pelo id), em A–Z. O centro de cada categoria vem do campo
// `categorias_centro` de GET /api/produto-cadastros/listas (M-203), lido ao abrir o produto (para
// travar a caixa) e de novo a cada abertura do menu. Abaixo da nota de hoje (que fica), a nota "Só as
// categorias do centro de custo X."; categoria atual de outro centro: no alto, acima das notas, "A
// categoria atual X é do centro Y." (nada troca sozinho: a caixa segue com a categoria atual). Produto
// sem centro (nem escolhido nem herdado, "—"): a caixa trava (cinza, não abre) com a dica "Escolha o
// centro de custo antes.". Trocar ou desmarcar o Centro de custo: a caixa e o menu seguem o centro novo
// na hora (sem recarregar, sem mexer na categoria). Sem o campo (o /listas antigo) ou sem centro em
// nenhuma categoria: o menu de antes (todas, sem nota nova, sem aviso, sem trava). A rota da troca
// (bulk-category), o "Alterar categoria" em massa e a lista do Produtos 2 não mudam. Menu no padrão
// (opções 12px, caixinha 16px azul, bling-layout.css); nota e aviso no texto pequeno e cinza da nota.
const P2_DICA_CATEGORIA_SEM_CENTRO='Escolha o centro de custo antes.';
// M-211 (01/12/2026): Composição e Produto modelo, na linha 1 entre Nome e Cor, no molde da Cor: caixa
// sem seta, escolha única por caixinhas (marcar outra troca, desmarcar tira), grava na hora no DaVinci
// (PUT /api/produto-regras, composicao_id / produto_modelo_id; a mesma chave sku_base da Cor, também no
// modo Consulta), vazio "—", só o administrador altera. Os menus mostram só os cadastros do centro de
// custo que VALE no produto (o escolhido; sem ele, o herdado — p2CentroQueVale), lidos a cada abertura
// (GET /api/produto-cadastros/composicoes ou /modelos?centro_custo_id=), em A–Z com o número na ordem
// (Kit 2 antes de Kit 10), com a nota "Só as composições do centro de custo X." / "Só os modelos do
// centro de custo X.". Na Composição, à direita de cada opção, a estrutura com a tag do produto
// (composicao_tag do GET: "+a003+a004" vira "+a003.pi+a004.pi"), em letra de máquina 12px cinza. Centro
// sem cadastro: só a frase "Nenhuma composição cadastrada no centro de custo X." / "Nenhum modelo
// cadastrado no centro de custo X.". Produto sem centro: a caixa trava com a dica "Escolha o centro de
// custo antes.". Valor de outro centro (o centro trocou depois): no alto do menu, "A composição atual X
// é do centro Y." / "O modelo atual X é do centro Y.", sem trocar sozinho.
// A composição RECONHECIDA pelo código (composicao_origem "reconhecida", o DaVinci calcula) aparece na
// caixa e marcada no menu: escolher outra grava; desmarcar a escolhida volta à reconhecida (PUT null); a
// reconhecida marcada de novo, ou desmarcada, não grava nada (ela vem do código). A dica da caixa:
// "Só as composições do centro de custo X (Cadastros › Estoque composição)." (com composição, começa por
// "Kit 1: +a001.pi. ") e "Só os modelos do centro de custo X (Cadastros › Estoque modelo).".
const P2_POR_CENTRO={
 composicao:{rota:'/api/produto-cadastros/composicoes',lista:'composicoes',id:'composicao_id',nome:'composicao',centroId:'composicao_centro_custo_id',centro:'composicao_centro_custo',aba:'Cadastros › Estoque composição',
  so:x=>`Só as composições do centro de custo ${x}`,nenhum:x=>`Nenhuma composição cadastrada no centro de custo ${x}.`,atual:(n,y)=>`A composição atual ${n} é do centro ${y}.`,
  gravou:d=>d.composicao?`Composição de ${d.sku_base}: ${d.composicao}${d.composicao_origem==='reconhecida'?' (reconhecida pelo código)':''}.`:`${d.sku_base} ficou sem composição.`},
 produto_modelo:{rota:'/api/produto-cadastros/modelos',lista:'modelos',id:'produto_modelo_id',nome:'produto_modelo',centroId:'produto_modelo_centro_custo_id',centro:'produto_modelo_centro_custo',aba:'Cadastros › Estoque modelo',
  so:x=>`Só os modelos do centro de custo ${x}`,nenhum:x=>`Nenhum modelo cadastrado no centro de custo ${x}.`,atual:(n,y)=>`O modelo atual ${n} é do centro ${y}.`,
  gravou:d=>d.produto_modelo?`Produto modelo de ${d.sku_base}: ${d.produto_modelo}.`:`${d.sku_base} ficou sem produto modelo.`},
};
const p2PorCentro=campo=>Object.hasOwn(P2_POR_CENTRO,String(campo));
// A–Z com o número na ordem (Kit 1, Kit 2 … Kit 10; M1 … M6, ME1, ME2, P1 … P8), como o DaVinci manda.
const p2OrdemNatural=(a,b)=>String(a??'').localeCompare(String(b??''),'pt-BR',{numeric:true,sensitivity:'base'});
// A estrutura de uma composição com a tag do produto em cada peça: "+a003+a004" e ".pi" →
// "+a003.pi+a004.pi" (peça já com tag perde a dela; sem tag no produto, como está).
function p2EstruturaComTag(estrutura,tag){
 const tags=typeof catalogListOf==='function'?catalogListOf('tags_envio'):[],fim=String(tag||'').trim().toLowerCase();
 const pecas=String(estrutura||'').toLowerCase().split('+').map(s=>s.trim()).filter(Boolean).map(p=>{const t=p2TagOf(p,tags)||(fim&&p.length>fim.length&&p.endsWith(fim)?fim:'');return t?p.slice(0,-t.length):p;});
 return pecas.map(p=>`+${p}${fim}`).join('');
}
// 10/12/2026 (Marco: o armazém não faz parte do código do produto): o menu Composição e a dica da
// caixa mostram as peças da composição sem armazém ("+a003+a004"), como o Código (SKU) da ficha. Antes
// (M-211) cada peça levava a tag do registro aberto ("+a003.pi+a004.pi").
const p2EstruturaSemArmazem=estrutura=>p2EstruturaComTag(estrutura,'');
// As categorias com o centro de cada uma ([{nome,id,centro}]); null = ainda não lidas, /listas sem o
// campo novo ou nenhuma categoria com centro (o menu de antes).
let p2CatCentros=null,p2CatCentrosSku='';
function p2CategoriasComCentro(listas){
 const lista=Array.isArray(listas?.categorias_centro)?listas.categorias_centro:null;
 if(!lista)return null;
 const out=lista.filter(c=>c&&c.nome!=null).map(c=>({nome:String(c.nome),id:c.centro_custo_id?String(c.centro_custo_id):'',centro:c.centro_custo?String(c.centro_custo):''}));
 return out.some(c=>c.id)?out:null;
}
// O centro que vale no produto: o escolhido; sem ele, o herdado (null = nenhum, Centro de custo "—").
function p2CentroQueVale(d){
 if(d?.centro_custo_id)return {id:String(d.centro_custo_id),nome:String(d.centro_custo||'')};
 if(d?.centro_custo_herdado?.id)return {id:String(d.centro_custo_herdado.id),nome:String(d.centro_custo_herdado.nome||'')};
 return null;
}
function loadP2CatCentros(sku){
 p2CatCentrosSku=sku;
 fetch('/api/produto-cadastros/listas',{credentials:'same-origin',headers:{Accept:'application/json'}})
  .then(r=>r.ok?r.json():null)
  .then(d=>{if(p2CatCentrosSku===sku)p2CatCentros=p2CategoriasComCentro(d);},()=>{if(p2CatCentrosSku===sku)p2CatCentros=null;})
  .finally(()=>{if(editingProduct===sku)refreshProductMenuCells();});
}
const p2MenuLabels={composicao:'Composição',produto_modelo:'Produto modelo',cor:'Cor',formato:'Formato',certificado:'Certificado',centro_custo:'Centro de custo',categoria:'Categoria',categoria_venda:'Categoria de venda',prioridade:'Prioridade',condicao:'Condição',tipo_estoque:'Tipo de estoque',tag_envio:'Tag de envio',origem_fiscal:'Origem fiscal'};
const p2OnlyInform=new Set(['tipo_estoque']);
// M-508 (05/12/2026): a ajuda do menu Formato, e a troca de Simples para Composto escolhida e ainda não salva
// ({sku, version, components}: as peças lidas do código pelo servidor). Só na tela até o Fechar.
const P2_FORMATO_AJUDA='Composto: o kit é montado com peças (aba Estrutura); estoque e custo vêm das peças. Código com "+" só pode ser Composto.';
let p2Formato=null;
const p2FormatoDe=sku=>p2Formato&&p2Formato.sku===sku&&editingProduct===sku&&state?.products?.find(p=>p.sku===sku)?.kind==='simple'?p2Formato:null;
// Quem troca: o administrador (state.me atrás da porta de acesso; sem saber quem é, vale a recusa do servidor, como no
// Copiar produto), num Simples, com o servidor aceitando a troca (no modo Consulta, state.consulta.commands).
const p2FormatoLivre=product=>!!product&&product.kind==='simple'&&(!state?.me||state.me.admin!==false)&&(!state.consulta?.active||(state.consulta.commands||[]).includes('product.to_kit'));
const P2_CONDICAO_NOTA='Só as condições cadastradas em Cadastros › Estoque condições.';
// M-204: `topo` = o aviso no alto (acima das notas) e `nota2` = a nota logo abaixo da nota de hoje;
// `vazio:false` = a lista vazia sem a frase de vazio.
const p2MenuVazio=()=>({campo:'',sku:'',state:'',opcoes:[],topo:'',nota:'',nota2:'',vazio:'',error:'',aviso:'',busy:false,atual:''});
let p2Menu=p2MenuVazio();
// O cadastro gravou Cor, Condição, DUIMP, Centro de custo, Condição de venda, Modelo, Certificado ou
// Categoria de venda no DaVinci (M-211: também Composição e Produto modelo): a lista (M-114 item 8)
// relê as colunas ao voltar do cadastro e desliga a marca.
let productRulesChanged=false;
const p2Arrow='<svg class="p2-menu-seta" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';
// A categoria do produto no ERP, pelo nome (é por ele que os Cadastros e o "Alterar categoria" a acham).
function productCategoryName(product){
 const id=product?.category?.id;if(!id)return '';
 const c=(state.categories||[]).find(c=>c.id===id);
 return String(c?.name||product.category?.path?.at?.(-1)?.name||'');
}
// A tag do fim do código pela lista dada (a mais longa que casar; sobra numeração), como skuTag.
function p2TagOf(sku,tags){const s=String(sku||'').trim().toLowerCase();return tags.map(t=>String(t).trim().toLowerCase()).filter(t=>t&&s.length>t.length&&s.endsWith(t)).sort((a,b)=>b.length-a.length)[0]||'';}
const p2Codes=linha=>(linha?.codigos||[]).join(', ');
// Travas e valores de cada caixa, a partir do que o DaVinci devolveu (d) e do produto do ERP.
function productMenuInfo(product){
 const kept=productRulesData[product.sku],d=kept?.state==='ok'?kept.data:null,busy=!kept||kept.state==='loading';
 const naoLeu='Não consegui ler do DaVinci agora. Feche e abra o produto de novo.',so='Só o administrador altera.';
 const lock=d?(d.pode_editar?'':so):(busy?'Carregando…':naoLeu);
 return {d,busy,lock,naoLeu};
}
function p2CentroValue(d){
 if(d?.centro_custo)return {text:d.centro_custo,grey:false,title:`Escolhido para este produto (o código ${d.sku_base} em todas as tags). Desmarque no menu para voltar ao departamento${d.centro_custo_herdado?` (${d.centro_custo_herdado.nome})`:''}.`};
 if(d?.centro_custo_herdado)return {text:d.centro_custo_herdado.nome,grey:true,title:`Em branco: usa ${d.centro_custo_herdado.nome} (${d.centro_custo_origem}).`};
 return {text:'—',grey:true,title:d?(d.centro_custo_origem?`Em branco: ${d.centro_custo_origem}.`:'Em branco: o produto não tem linha na tela Vendas nem categoria com centro de custo.'):''};
}
// M-143 (28/11/2026): a Categoria de venda que o DaVinci leu agora (bloco categoria_venda: o caso, a que
// vale, as opções e a nota). Travada fora dos casos "produto" (sem linha) e "linha".
const p2VendaBloco=d=>d?.categoria_venda&&typeof d.categoria_venda==='object'?d.categoria_venda:null;
function p2VendaValue(product,d,busy){
 const m=p2Menu;
 if(m.busy&&m.campo==='categoria_venda'&&m.sku===product.sku&&m.escolha)return m.escolha;
 if(!d)return {text:busy?'…':'—',grey:true,title:''};
 const cv=p2VendaBloco(d),outra=cv?.guardada_outra_tabela;
 const text=cv?.nome?(cv.ativa===false?`${cv.nome} (inativa)`:cv.nome):'—';
 const title=[cv?.nota||'',outra?.nome?`A guardada no produto (${outra.nome}${outra.tabela?`, de ${outra.tabela}`:''}) não é da tabela de contas do centro de custo de agora: conta como vazia.`:''].filter(Boolean).join('\n');
 return {text,grey:!cv?.nome,title};
}
// M-125: os três menus obrigatórios ganham " *" no rótulo; `falta` = vazio (true), preenchido (false)
// ou ainda não lido (null, sem marca). A dica só na Categoria de venda, só enquanto vazia.
// `travada`: desligada sem texto a mais na dica (a nota do caso já diz por quê, M-143).
// 07/12/2026 (M-595): + Cor, Formato e Condição (" *" e a marca, sem dica nova).
// M-742 (10/12/2026): no centro de custo Insumos a Categoria de venda e a DUIMP padrão não são obrigatórias
// (sem " *" e sem a marca), como no Novo produto.
const p2MenuObrigatorios=new Set(['cor','formato','centro_custo','categoria','categoria_venda','condicao']);
const p2Insumos=sku=>/^insumos$/i.test(String(p2CentroQueVale(productRulesData[sku]?.data)?.nome||'').trim());
function p2MenuBox(campo,{text,grey=false,empty=false,title='',lock='',travada=false,busy=false,arrow=true,falta=null,dica=''}){
 const open=p2Menu.campo===campo&&p2Menu.sku===editingProduct,label=p2MenuLabels[campo],obrigatorio=p2MenuObrigatorios.has(campo)&&!(campo==='categoria_venda'&&p2Insumos(editingProduct));
 const hint=[title,lock,falta&&dica].filter(Boolean).join('\n');
 return `<label class="p2-menu-cell"${falta&&dica?` title="${esc(hint)}"`:''}>${label}${obrigatorio?' *':''}<button type="button" class="p2-menu-caixa${grey?' is-herdado':''}${empty?' is-vazio':''}${arrow?'':' sem-seta'}" data-p2-menu="${campo}" aria-haspopup="true" aria-expanded="${open}" title="${esc(hint)}"${lock||travada?' disabled':''}${busy?' aria-busy="true"':''}${obrigatorio?p2Marca(falta):''}><span>${esc(text)}</span>${arrow?p2Arrow:''}</button></label>${open?p2MenuPopup(campo):''}`;
}
function p2MenuPopup(campo){
 const m=p2Menu,label=p2MenuLabels[campo];let body;
 if(m.state==='loading')body='<p class="p2-menu-nota">Carregando…</p>';
 else if(m.state==='erro')body=`<p class="p2-menu-nota erro" role="alert">${esc(m.error||'Não consegui ler as opções agora. Tente de novo.')}</p>`;
 else body=(m.topo?`<p class="p2-menu-nota">${esc(m.topo)}</p>`:'')+(m.nota?`<p class="p2-menu-nota">${esc(m.nota)}</p>`:'')+(m.nota2?`<p class="p2-menu-nota">${esc(m.nota2)}</p>`:'')+(m.aviso?`<p class="p2-menu-nota erro" role="alert">${esc(m.aviso)}</p>`:'')+(m.opcoes.length?m.opcoes.map(o=>`<label class="p2-menu-linha${o.disabled?' is-info':''}"${o.title?` title="${esc(o.title)}"`:''}><input type="checkbox" data-p2-menu-opcao="${esc(o.value)}"${o.checked?' checked':''}${m.busy||o.disabled?' disabled':''}><span>${esc(o.label)}</span>${o.extra?`<span class="p2-menu-estrutura">${esc(o.extra)}</span>`:''}</label>`).join(''):m.vazio===false?'':`<p class="p2-menu-nota">${esc(m.vazio||'Nenhuma opção cadastrada.')}</p>`)+(m.busy?'<p class="p2-menu-nota" aria-busy="true">Gravando…</p>':'');
 return `<div class="p2-menu" role="dialog" aria-label="${esc(label)}" data-p2-menu-box="${campo}">${body}</div>`;
}
// M-142: Certificado. A caixa mostra só o tipo; a dica, a certificação inteira e de onde ela vem. Sem o
// DaVinci, o que a cópia da Tabela de Preços do ERP tem (travada). Enquanto grava, já mostra a escolhida.
function p2CertificadoTitle(c){
 if(!c)return '';
 const f=c.familia||'',de={coluna_sku:`Ligada ao código ${f} em Compras › Certificações (vale para todas as tags e os kits).`,linha:`A gravada na linha da tela Vendas (nada escolhido para o código ${f}).`,nenhum:`Sem certificado: desmarcado para o código ${f}, mesmo com um na linha da tela Vendas.`}[c.origem];
 return [c.id?c.rotulo:'',de||(c.id?'':`Sem certificado para o código ${f}.`)].filter(Boolean).join('\n');
}
function p2CertificadoValue(product,d,busy){
 const m=p2Menu;
 if(m.busy&&m.campo==='certificado'&&m.sku===product.sku&&m.escolha)return m.escolha;
 if(d){const c=d.certificado&&typeof d.certificado==='object'?d.certificado:null,title=p2CertificadoTitle(c);return c?.tipo?{text:c.tipo,title}:{text:'—',empty:true,title};}
 const t=String(product.price_table?.certificate||'');
 return t?{text:t,title:'Lido da tela Vendas do DaVinci'}:{text:busy?'…':'—',empty:true,title:''};
}
// M-211: Composição e Produto modelo — o valor ("—" em cinza sem nenhum; enquanto grava, a escolhida),
// a dica (o centro que vale; sem centro, "Escolha o centro de custo antes.") e a trava sem centro.
function p2PorCentroBox(campo,product,d,busy,lock){
 const cfg=P2_POR_CENTRO[campo],m=p2Menu,centro=d?p2CentroQueVale(d):null;
 let value;
 if(m.busy&&m.campo===campo&&m.sku===product.sku&&m.escolha)value=m.escolha;
 else if(!d)value={text:busy?'…':'—',empty:true};
 else value=d[cfg.nome]?{text:String(d[cfg.nome])}:{text:'—',empty:true};
 let title='';
 if(d&&!centro)title=P2_DICA_CATEGORIA_SEM_CENTRO;
 else if(d){title=`${cfg.so(centro.nome)} (${cfg.aba}).`;if(campo==='composicao'&&d.composicao)title=`${d.composicao}${d.composicao_estrutura?`: ${p2EstruturaSemArmazem(d.composicao_estrutura)}`:''}. ${title}`;}
 return {...value,title,lock,travada:!!d&&!centro,busy,arrow:false};
}
// Sem cor: "—" em cinza. Enquanto grava, a caixa já mostra a escolhida; falhou, volta (p2ChooseCor).
function p2CorValue(product,d,busy){
 const m=p2Menu;
 if(m.busy&&m.campo==='cor'&&m.sku===product.sku&&m.escolha)return m.escolha;
 if(d)return d.cor?{text:d.cor}:{text:'—',empty:true};
 return {text:busy?'…':'—',empty:true};
}
// M-463 (04/12/2026): Tag de envio do produto simples que não a traz no fim do código (z0218): a tag em que o estoque
// dele conta, guardada no DaVinci. No molde da Cor, em cima da tabela da aba Envio; o código que termina em tag não tem
// a caixa. Em branco, em cinza, a padrão da mala e do eletro. Sem as tags ou com o DaVinci de antes, sem a caixa.
function productTagEnvio(product){
 const {d,busy,lock}=productMenuInfo(product),m=p2Menu,lida=numeroLer(product.sku,numeroCategoria(product),numeroTags(),{});
 if(product.kind!=='simple'||String(product.sku).includes('+')||lida.escrita||!numeroTags().length||!(d?Object.hasOwn(d,'tag_envio'):catalogLists.tags_produtos))return '';
 const gravada=d?d.tag_envio:numeroTagGravada(product.sku),value=m.busy&&m.campo==='tag_envio'&&m.sku===product.sku&&m.escolha||{text:gravada||lida.tag||'—',grey:!gravada};
 return `<div class="product-head-cell catalog-bar-filter">${p2MenuBox('tag_envio',{...value,title:`A tag em que o estoque do ${product.sku} conta.`,lock,busy,arrow:false})}</div>`;
}
// Condição: a marcada (M-201: uma só; o produto que ainda tem duas, de antes, mostra as duas na ordem do
// DaVinci, A–Z, por vírgula); nenhuma = "—" em cinza. Enquanto grava, a caixa já mostra a troca; depois,
// o que o DaVinci devolveu (falhou: o que era).
function p2CondicaoValue(product,d,busy){
 const m=p2Menu;
 if(m.busy&&m.campo==='condicao'&&m.sku===product.sku&&m.escolha)return m.escolha;
 if(!d)return {text:busy?'…':'—',empty:true};
 const nomes=Array.isArray(d.condicao_nomes)?d.condicao_nomes.map(String):[];
 return nomes.length?{text:nomes.join(', ')}:{text:'—',empty:true};
}
// M-533 (06/12/2026): Origem fiscal (aba Fiscal) — o Código que o DaVinci guarda no produto (origem_fiscal, de
// Cadastros › Origem fiscal, pelo código sem a tag; o kit tem a sua), escrito como o cadastro ("0 - Nacional, exceto
// as indicadas nos códigos 3, 4, 5 e 8": origem_fiscal_texto). Na caixa, o que não cabe termina em "…"; a dica traz
// o texto inteiro. Sem origem, "—". Trava como o NCM: só o administrador muda (também no modo Consulta), e não
// enquanto carrega ou sem ler do DaVinci; o DaVinci de antes (GET sem a chave) deixa travada, sem erro. Enquanto
// grava, a caixa já mostra a escolhida; depois, o que o DaVinci devolveu (falhou: o que era).
function p2OrigemValue(product,d,busy,lock){
 const m=p2Menu,base={lock,busy,arrow:false};
 if(m.busy&&m.campo==='origem_fiscal'&&m.sku===product.sku&&m.escolha)return {...base,...m.escolha};
 if(!d)return {...base,text:busy?'…':'—',empty:true};
 if(!Object.hasOwn(d,'origem_fiscal'))return {text:'—',empty:true,travada:true,arrow:false};
 const texto=String(d.origem_fiscal_texto??d.origem_fiscal??'').trim();
 return {...base,...(texto?{text:texto}:{text:'—',empty:true}),title:p2Juntar(texto,`Vale para o código ${d.sku_base} em todas as tags.`)};
}
function productMenuCells(product){
 const {d,busy,lock}=productMenuInfo(product),loading=busy?'…':'—',kit=product.kind==='kit',pendente=!!p2FormatoDe(product.sku);
 const centro=d?p2CentroValue(d):{text:loading,grey:true,title:''};
 const categoria=productCategoryName(product);
 const cv=p2VendaBloco(d),comLinha=cv?.caso==='linha'||cv?.caso==='linha_outro_centro';
 const cert=d?.certificado&&typeof d.certificado==='object'?d.certificado:null;
 // M-204: o centro de cada categoria, lido ao abrir o produto; sem centro no produto (e com o centro das
 // categorias lido), a Categoria trava com a dica.
 if(product.kind!=='service'&&p2CatCentrosSku!==product.sku)loadP2CatCentros(product.sku);
 const catSemCentro=!!d&&!!p2CatCentros&&!p2CentroQueVale(d);
 return {
  // M-211: Composição e Produto modelo, entre Nome e Cor.
  composicao:p2MenuBox('composicao',p2PorCentroBox('composicao',product,d,busy,lock)),
  produto_modelo:p2MenuBox('produto_modelo',p2PorCentroBox('produto_modelo',product,d,busy,lock)),
  // M-595: obrigatória; sem o DaVinci, sem marca.
  cor:p2MenuBox('cor',{...p2CorValue(product,d,busy),title:'Só as cores cadastradas em Cadastros › Estoque cor.',lock,busy,arrow:false,falta:d?!d.cor:null}),
  // M-142: sem " *"; o kit (código com "+") herda o da primeira peça e trava.
  certificado:p2MenuBox('certificado',{...p2CertificadoValue(product,d,busy),lock:lock||(cert?.kit?(cert.dica_kit||'Herdado da primeira peça; mude no produto.'):''),busy,arrow:false}),
  // Abre em qualquer modo e para qualquer pessoa (não depende do DaVinci); M-508: com a troca escolhida, "Composto".
  // M-595: obrigatório e sempre preenchido (Simples ou Composto).
  formato:p2MenuBox('formato',{text:kit||pendente?'Composto':'Simples',title:'Informa se o produto é simples ou composto (kit).',arrow:false,falta:false}),
  ...(kit||pendente?{tipo_estoque:p2MenuBox('tipo_estoque',{text:'Virtual',title:'Virtual · baixa nas peças',arrow:false})}:{}),
  // M-125: o centro herdado (o departamento, em cinza) conta como preenchido; sem o DaVinci, sem marca.
  centro_custo:p2MenuBox('centro_custo',{...centro,lock,busy,falta:d?!d.centro_custo&&!d.centro_custo_herdado:null}),
  // Serviço não tem categoria (como o select antigo de Características, que ficava escondido).
  // M-204: travada sem centro de custo, com a dica (como a Categoria de venda travada mostra a dela).
  categoria:product.kind==='service'?'':p2MenuBox('categoria',{text:categoria||'Sem categoria',grey:!categoria,title:catSemCentro?P2_DICA_CATEGORIA_SEM_CENTRO:'A categoria do produto no ERP (a do "Filtrar" da coluna Produto categoria no Layout e do "Alterar categoria" da Configuração).',lock,travada:catSemCentro,busy,falta:!categoria}),
  // M-143: o caso que o DaVinci leu agora (sem linha: a do produto; com linha: a da linha). Fora de
  // "produto" e "linha", travada com a nota do caso na dica. A guardada de outra tabela conta como vazia.
  categoria_venda:p2MenuBox('categoria_venda',{...p2VendaValue(product,d,busy),lock,travada:!!d&&!cv?.editavel,busy,falta:d?!cv?.segment_id:null,dica:comLinha?P2_DICA_LINHA:d?.linha?P2_DICA_VENDA_PRODUTO_LINHA:P2_DICA_VENDA_PRODUTO}),
  // M-366: a tabela da aba Envio. M-372: com as regras de prioridade.
  prioridade:productEnvio(product),
  // M-595: obrigatória (nenhuma marcada = vazia); sem o DaVinci, sem marca.
  condicao:p2MenuBox('condicao',{...p2CondicaoValue(product,d,busy),title:P2_CONDICAO_NOTA,lock,busy,arrow:false,falta:d?!(Array.isArray(d.condicao_nomes)&&d.condicao_nomes.length):null}),
  // M-533: a 1ª caixa da aba Fiscal.
  origem_fiscal:p2MenuBox('origem_fiscal',p2OrigemValue(product,d,busy,lock)),
 };
}
// M-366: as tags de Cadastros chegaram ou mudaram com o cadastro aberto (loadCatalogLists).
function productTagsChegaram(){
 const codigo=document.querySelector('#product-edit-form [data-campo=codigo] input');if(codigo)codigo.value=numeroEscrito(editingProduct);
 p2StructureTagsChegaram();
 refreshProductMenuCells();
}
function refreshProductMenuCells(){
 const form=document.getElementById('product-edit-form'),product=state?.products?.find(p=>p.sku===editingProduct);
 if(!form||!product)return;
 const cells=productMenuCells(product);
 for(const campo of Object.keys(p2MenuLabels)){const box=form.querySelector(`[data-campo=${campo}]`);if(box)box.innerHTML=cells[campo];}
}
function p2Close(redraw=true){p2Menu=p2MenuVazio();if(redraw)refreshProductMenuCells();}
async function p2Get(url){
 let r;try{r=await fetch(url,{credentials:'same-origin',headers:{Accept:'application/json'}});}catch(_){throw new Error('Sem resposta do DaVinci. Tente de novo.');}
 const data=await r.json().catch(()=>null);
 if(!r.ok)throw new Error(p2RefusalText(data)||(r.status===403?'Sem permissão para ler esta lista.':'Não consegui ler as opções agora. Tente de novo.'));
 return data;
}
function p2Send(method,url,body){return productAuto(p2SendNow(method,url,body));}
async function p2SendNow(method,url,body){
 let r;try{r=await fetch(url,{method,credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify(body)});}catch(_){throw new Error('Sem resposta do DaVinci. Confira a tela Vendas antes de tentar de novo.');}
 const data=await r.json().catch(()=>null);
 if(!r.ok)throw new Error(p2RefusalText(data)||(r.status===403?'Só o administrador altera este campo.':'O DaVinci não aceitou agora. Tente de novo.'));
 return data||{};
}
// As opções de cada menu, lidas agora.
async function p2Options(campo,sku){
 const product=state.products.find(p=>p.sku===sku),kit=product?.kind==='kit';
 // M-508: só a opção que muda alguma coisa fica ligada — Composto no Simples; com a troca escolhida, Simples (desfaz).
 if(campo==='formato'){
  const pendente=!!p2FormatoDe(sku),livre=p2FormatoLivre(product);
  return {opcoes:[{value:'simple',label:'Simples',checked:!kit&&!pendente,disabled:!livre||!pendente},{value:'kit',label:'Composto',checked:kit||pendente,disabled:!livre||pendente}],nota:P2_FORMATO_AJUDA};
 }
 // M-508 (revisão): com a troca para Composto escolhida e ainda não salva, Virtual, como a caixa (productMenuCells).
 if(campo==='tipo_estoque'){const virtual=kit||!!p2FormatoDe(sku);return {opcoes:[{value:'virtual',label:'Virtual',checked:virtual,disabled:true},{value:'physical',label:'Físico',checked:!virtual,disabled:true}]};}
 if(campo==='cor'){
  const data=await p2Get('/api/produto-cadastros/cores'),marcada=String(productRulesData[sku]?.data?.cor_id||'');
  const cores=Array.isArray(data?.cores)?data.cores:[];
  return {opcoes:cores.map(c=>({value:String(c.id),label:String(c.nome),checked:String(c.id)===marcada})),vazio:'Nenhuma cor cadastrada.'};
 }
 // M-211: Composição e Produto modelo — só os do centro que vale, lidos agora.
 if(p2PorCentro(campo)){
  const cfg=P2_POR_CENTRO[campo],d=productRulesData[sku]?.data||{},centro=p2CentroQueVale(d);
  if(!centro)return {fechar:true};
  const data=await p2Get(`${cfg.rota}?centro_custo_id=${encodeURIComponent(centro.id)}`),marcada=String(d[cfg.id]||'');
  const lista=(Array.isArray(data?.[cfg.lista])?data[cfg.lista]:[]).filter(c=>c&&c.id!=null&&String(c.centro_custo_id??'')===centro.id).sort((a,b)=>p2OrdemNatural(a.nome,b.nome));
  const topo=d[cfg.centroId]&&String(d[cfg.centroId])!==centro.id?cfg.atual(d[cfg.nome],d[cfg.centro]):'';
  const opcoes=lista.map(c=>({value:String(c.id),label:String(c.nome),checked:String(c.id)===marcada,extra:campo==='composicao'?p2EstruturaSemArmazem(c.estrutura):''}));
  // Centro sem cadastro: só a frase (sem a nota do alto).
  return opcoes.length?{opcoes,topo,nota:`${cfg.so(centro.nome)}.`}:{opcoes,topo,vazio:cfg.nenhum(centro.nome)};
 }
 if(campo==='tag_envio'){const marcada=productRulesData[sku]?.data?.tag_envio;return {opcoes:numeroTags().map(t=>({value:t,label:t,checked:t===marcada}))};}
 // M-533: Origem fiscal — as de Cadastros › Origem fiscal, lidas agora, na ordem do Código (0 a 8), cada uma com o
 // texto inteiro ("0 - Nacional, exceto as indicadas nos códigos 3, 4, 5 e 8"), quebrando a linha no menu.
 if(campo==='origem_fiscal'){
  const data=await p2Get('/api/origens-fiscais'),marcada=String(productRulesData[sku]?.data?.origem_fiscal??'');
  const lista=(Array.isArray(data?.origens)?data.origens:[]).filter(o=>o&&o.codigo!=null&&String(o.codigo)!=='').sort((a,b)=>Number(a.codigo)-Number(b.codigo));
  return {opcoes:lista.map(o=>({value:String(o.codigo),label:String(o.texto||`${o.codigo} - ${o.descricao??''}`),checked:String(o.codigo)===marcada})),vazio:'Nenhuma origem em Cadastros › Origem fiscal.'};
 }
 if(campo==='condicao'){
  const data=await p2Get('/api/produto-cadastros/condicoes'),marcadas=new Set((productRulesData[sku]?.data?.condicao_ids||[]).map(String));
  // M-201: em A–Z (o DaVinci já manda assim; a tela garante).
  const lista=(Array.isArray(data?.condicoes)?data.condicoes:[]).slice().sort((a,b)=>String(a.nome).localeCompare(String(b.nome),'pt-BR',{sensitivity:'base'}));
  return {opcoes:lista.map(c=>({value:String(c.id),label:String(c.nome),checked:marcadas.has(String(c.id))})),nota:P2_CONDICAO_NOTA,vazio:'Nenhuma condição cadastrada.'};
 }
 if(campo==='centro_custo'){
  const list=await p2Get('/api/centros-custo'),d=productRulesData[sku]?.data||{};
  const marcado=d.centro_custo_id||d.centro_custo_herdado?.id||'';
  const nota=d.centro_custo_id?`Escolhido para este produto. Desmarque para voltar ao departamento${d.centro_custo_herdado?` (${d.centro_custo_herdado.nome})`:''}.`:d.centro_custo_herdado?`Em branco: usa ${d.centro_custo_herdado.nome} (${d.centro_custo_origem}).`:'Em branco: o produto ainda não tem departamento.';
  return {opcoes:(Array.isArray(list)?list:[]).map(c=>({value:String(c.id),label:String(c.nome),checked:String(c.id)===marcado})),nota,vazio:'Nenhum centro de custo em Cadastros › Centro de custo.'};
 }
 if(campo==='categoria'){
  const listas=await p2Get('/api/produto-cadastros/listas');
  const atual=productCategoryName(product),names=(listas?.categorias||[]).map(String),hit=names.find(n=>n.toLowerCase()===atual.toLowerCase());
  const nota='A mesma troca do "Alterar categoria" da Configuração, só para este produto.'+(atual&&!hit?` A categoria atual (${atual}) não está em Cadastros › Estoque categoria.`:''),vazio='Nenhuma categoria em Cadastros › Estoque categoria.';
  // M-204: só as do centro que vale (pelo id). Sem o centro das categorias: o menu de antes.
  const comCentro=p2CategoriasComCentro(listas);p2CatCentros=comCentro;p2CatCentrosSku=sku;
  if(!comCentro)return {opcoes:names.map(n=>({value:n,label:n,checked:n===hit})),atual,nota,vazio};
  const kept=productRulesData[sku],centro=p2CentroQueVale(kept?.state==='ok'?kept.data:null);
  if(!centro)return {fechar:true};
  const centroDe=new Map(comCentro.map(c=>[c.nome.toLowerCase(),c])),daAtual=atual?centroDe.get(atual.toLowerCase()):null;
  const doCentro=names.filter(n=>centroDe.get(n.toLowerCase())?.id===centro.id);
  const topo=daAtual?.id&&daAtual.id!==centro.id?`A categoria atual ${atual} é do centro ${daAtual.centro}.`:'';
  // Centro sem categoria: a nota do centro já explica a lista vazia (há categorias, de outros centros;
  // a frase de vazio diria que não há nenhuma). vazio:false = sem a linha de vazio.
  return {opcoes:doCentro.map(n=>({value:n,label:n,checked:n===hit})),atual,topo,nota,nota2:`Só as categorias do centro de custo ${centro.nome}.`,vazio:false};
 }
 // M-142: Certificado — todas as certificações e a marcada, lidas agora.
 if(campo==='certificado'){
  const data=await p2Get(rulesUrl(sku,'/certificacoes'));
  if(data?.kit)throw new Error(`Certificado ${data.dica_kit||'herdado da primeira peça; mude no produto'}.`);
  if(!data?.pode_editar)throw new Error('Só o administrador altera.');
  const marcado=String(data.marcado||''),lista=Array.isArray(data.opcoes)?data.opcoes:[];
  return {opcoes:lista.map(o=>({value:String(o.id),label:String(o.rotulo),title:String(o.rotulo),checked:String(o.id)===marcado,tipo:o.tipo||'',garantia:o.garantia_meses??null})),marcado,nota:String(data.nota||''),vazio:'Nenhuma certificação em Compras › Certificações.'};
 }
 // Categoria de venda (M-143): o caso relido agora no DaVinci (a categoria atual e as opções ATIVAS da
 // tabela de contas do centro que vale, em A–Z).
 const data=await p2Get(rulesUrl(sku));productRulesData[sku]={state:'ok',data};
 const cv=p2VendaBloco(data),travada=cv?.editavel?'':(cv?.nota||'Sem categorias de venda para escolher.');
 if(travada||!data.pode_editar)throw new Error(travada||'Só o administrador altera.');
 const atual=String(cv.segment_id??'');
 return {opcoes:(Array.isArray(cv.opcoes)?cv.opcoes:[]).map(o=>({value:String(o.segment_id),label:String(o.nome),checked:String(o.segment_id)===atual,product_type:o.product_type})),nota:String(cv.nota||'')+(cv.ativa===false?` A categoria atual (${cv.nome}) está inativa.`:''),vazio:cv.caso==='produto'?`${cv.tabela||'A tabela de contas deste centro de custo'} não tem categoria de venda ativa.`:'O departamento desta linha não tem categoria de venda ativa.'};
}
async function p2Open(campo){
 const sku=editingProduct;
 if(p2Menu.busy)return;
 if(p2Menu.campo===campo&&p2Menu.sku===sku){p2Close();return;}
 p2Menu={...p2MenuVazio(),campo,sku,state:'loading'};refreshProductMenuCells();
 try{
  const o=await p2Options(campo,sku);if(p2Menu.campo!==campo||p2Menu.sku!==sku)return;
  // M-204: a Categoria de produto sem centro não abre (a caixa redesenhada já vem travada, com a dica).
  if(o.fechar){p2Close();return;}
  Object.assign(p2Menu,{state:'ok',...o});
 }
 catch(e){if(p2Menu.campo!==campo||p2Menu.sku!==sku)return;Object.assign(p2Menu,{state:'erro',error:e.message});}
 refreshProductMenuCells();
}
// 02/12/2026: o cadastro do produto foi liberado para alteração com o Bling ainda sendo lido. O modo
// Consulta só trava o cadastro se o servidor não disser que aceita product.update
// (state.consulta.commands, consulta.py PRODUCT_COMMANDS). Trocar o código continua esperando a troca.
const p2Travado=()=>!!state.consulta?.active&&!(state.consulta.commands||[]).includes('product.update');
const p2Dirty=()=>productChanges().length>0;
function p2Busy(on){p2Menu.busy=on;refreshProductMenuCells();}
async function p2ChooseCentro(sku,d,value){
 const escolhido=d.centro_custo_id||'',herdado=d.centro_custo_herdado?.id||'';
 if(!escolhido&&value===herdado){p2Close();return;}
 const novo=value===escolhido?null:value;
 p2Busy(true);
 try{
  const data=await rulesRequest('PUT',rulesUrl(sku),{centro_custo_id:novo});productRulesData[sku]={state:'ok',data};p2Close(false);productRulesChanged=true;
  // M-143: no produto sem linha, a categoria de venda de outra tabela de contas sai junto (o aviso vem do DaVinci).
  const avisos=(Array.isArray(data.avisos)?data.avisos:[]).filter(a=>typeof a==='string'&&a);
  message((novo===null?`Centro de custo de ${data.sku_base} em branco: volta a usar o departamento${data.centro_custo_herdado?` (${data.centro_custo_herdado.nome})`:''}.`:`Centro de custo de ${data.sku_base}: ${data.centro_custo}.`)+(avisos.length?' '+avisos.join(' '):''));
 }catch(e){p2Menu.busy=false;message(e.message,true);}
 refreshProductMenuCells();refreshProductRulesCells();
}
async function p2ChooseCategoria(sku,value){
 if(value.toLowerCase()===String(p2Menu.atual||'').toLowerCase()){p2Close();return;}
 if(productUnsaved()&&!await productMayLeave(true))return;
 p2Busy(true);
 try{
  const r=await productAuto(erpPost('/api/erp-local/catalog/bulk-category',{skus:[sku],category:value,todas_as_tags:true}));
  const pulou=(r.skipped||[])[0];p2Close(false);
  // As regras são relidas com o produto INTEIRO (a linha da Tabela de Preços e a categoria nova):
  // o /state traz o produto leve, sem a linha, e reler com ele mostraria "Produto sem linha" e o
  // centro herdado errado. Quem relê é o render de quando o produto inteiro chegar.
  // M-366: a troca vale para todas as tags; nenhuma cópia guardada do produto inteiro serve mais.
  for(const k in fullProducts)delete fullProducts[k];
  delete productRulesData[sku];await refresh().catch(()=>{});
  message(pulou?`Categoria de ${sku}: ${pulou.reason}`:`Categoria de ${sku} trocada para ${value}.`);
  if(editingProduct===sku&&!state.products.find(p=>p.sku===sku)?.light)loadProductRules(sku);
 }catch(e){
  // M-366: a recusa de outro código do número vem com ele na frente ("dg054.sp: …").
  const outro=e.recusado&&envioGrupo(state.products.find(p=>p.sku===sku)||{sku})?.codigos.some(c=>c.sku!==sku&&e.message.startsWith(c.sku));
  p2Menu.busy=false;refreshProductMenuCells();message(e.message+(outro?' Nada foi salvo.':''),true);
 }
}
// M-143: caso "linha" — a linha inteira da Tabela de Preços, com confirmação (PATCH product_type, o
// mesmo de cada opção); caso "produto" — guardada no produto, na hora (p2ChooseVendaProduto).
async function p2ChooseVenda(sku,d,value){
 const cv=p2VendaBloco(d);
 if(cv?.caso==='produto'){await p2ChooseVendaProduto(sku,cv,value);return;}
 const linha=d.linha,opt=cv?.caso==='linha'?(cv.opcoes||[]).find(o=>String(o.segment_id)===value):null;
 if(!opt||!linha)return;
 if(value===String(cv.segment_id??'')){p2Close();return;}
 p2Close();
 const ok=await p2Confirm(`Trocar a categoria de venda para ${opt.nome}`,`Isso muda a margem/frete da linha ${linha.nome} (${p2Codes(linha)}) na tela Vendas. Continuar?`,'Continuar');
 if(!ok||editingProduct!==sku)return;
 try{await p2Send('PATCH','/api/pricing/products/'+encodeURIComponent(linha.id),{product_type:opt.product_type});productRulesChanged=true;}
 catch(e){message(e.message,true);return;}
 try{
  const data=await p2Get(rulesUrl(sku));productRulesData[sku]={state:'ok',data};
  message(`Categoria de venda da linha ${linha.nome}: ${p2VendaBloco(data)?.nome||data.linha?.categoria_venda||opt.nome}. Vale para todas as cores e tags da linha.`);
 }catch(_){message(`Categoria de venda da linha ${linha.nome} trocada para ${opt.nome}. Não consegui reler a linha agora: feche e abra o produto para conferir.`);}
 refreshProductMenuCells();refreshProductRulesCells();
}
// Sem linha: marcar outra troca; desmarcar a marcada deixa vazio. Grava na hora, sem confirmação (não
// mexe em preço). Falhou: a caixa volta ao que era e a tela mostra o motivo do DaVinci.
async function p2ChooseVendaProduto(sku,cv,value){
 const atual=String(cv.segment_id??''),novo=value===atual?null:value,opt=p2Menu.opcoes.find(o=>o.value===value);
 p2Menu.escolha=novo===null?{text:'—',grey:true}:{text:opt?.label||'…'};
 p2Busy(true);
 try{
  const data=await rulesRequest('PUT',rulesUrl(sku),{categoria_venda_id:novo});productRulesData[sku]={state:'ok',data};productRulesChanged=true;
  const agora=p2VendaBloco(data);
  message(agora?.nome?`Categoria de venda de ${data.sku_base}: ${agora.nome}.`:`${data.sku_base} ficou sem categoria de venda.`);
 }catch(e){message(e.message,true);}
 if(p2Menu.campo==='categoria_venda'&&p2Menu.sku===sku)p2Close(false);
 refreshProductMenuCells();refreshProductRulesCells();
}
// M-142: Certificado — marcar outra troca (move o código na coluna SKU da Certificações); desmarcar a
// marcada deixa o código sem certificado. Grava na hora; a resposta traz Modelo, Número e Validade.
async function p2ChooseCertificado(sku,d,value){
 const atual=String(p2Menu.marcado??d.certificado?.id??''),novo=value===atual?null:value,opt=p2Menu.opcoes.find(o=>o.value===value);
 p2Menu.escolha=novo===null||!opt?.tipo?{text:'—',empty:true}:{text:opt.tipo};
 p2Busy(true);
 try{
  const data=await rulesRequest('PUT',rulesUrl(sku),{certificado_id:novo});productRulesData[sku]={state:'ok',data};productRulesChanged=true;
  const c=data.certificado||{},f=c.familia||data.sku_base;
  message(c.id?`Certificado de ${f}: ${c.rotulo||c.tipo||''}.${c.garantia_meses?` A garantia dela (${c.garantia_meses} meses) passa aos produtos da tela Vendas deste código.`:''}`:`${f} ficou sem certificado.`);
 }catch(e){message(e.message,true);}
 if(p2Menu.campo==='certificado'&&p2Menu.sku===sku)p2Close(false);
 refreshProductMenuCells();refreshProductRulesCells();
}
// Janela de confirmação simples (Cancelar / Continuar): resolve true só no Continuar.
function p2Confirm(title,text,okLabel){
 return new Promise(resolve=>{
  const dialog=openProductDialog('p2-confirmar',esc(title),`<p class="p2-dialog-info" data-p2-confirmar-texto>${esc(text)}</p><div class="form-footer"><button type="button" class="secondary" data-p2-confirmar="nao">Cancelar</button><button type="button" data-p2-confirmar="sim">${esc(okLabel)}</button></div>`);
  let done=false;
  const end=v=>{if(done)return;done=true;resolve(v);if(dialog.isConnected){if(dialog.open&&dialog.close)dialog.close();else dialog.remove();}};
  dialog.addEventListener('click',e=>{const b=e.target.closest('[data-p2-confirmar]');if(b)end(b.dataset.p2Confirmar==='sim');});
  dialog.addEventListener('close',()=>end(false));
 });
}
// Cor: marcar outra troca; desmarcar a marcada deixa o produto sem cor. Grava na hora.
// M-508 (05/12/2026): Formato de Simples para Composto. Escolher Composto lê do servidor (GET
// /products/{sku}/formato-composto, só lê) as peças do código — as partes do "+", Qtde 1, a repetida numa linha só
// com a Qtde somada — e a ficha mostra a aba Estrutura com elas, editável como em qualquer kit (+ Adicionar outro
// item, lixeira). Nada é gravado aqui: quem grava é o Fechar (productConvert). Com saldo, reserva, peça de outro kit
// ou peça que não existe no cadastro, a frase do servidor aparece já agora e nada muda. Simples de novo, antes de
// salvar, desfaz a escolha.
async function p2ChooseFormato(sku,value){
 const product=state.products.find(p=>p.sku===sku);
 if(sku!==editingProduct||p2Menu.busy||p2Menu.state!=='ok'||!p2FormatoLivre(product))return;
 const pendente=p2FormatoDe(sku);
 if(value==='simple'||value!=='kit'||pendente){
  p2Close(false);
  if(value==='simple'&&pendente){p2Formato=null;render();}else refreshProductMenuCells();
  return;
 }
 // M-508 (revisão, 05/12/2026): aqui só se lê — o menu diz "Carregando…" (nunca "Gravando…") e não prende os outros
 // menus da ficha. Fechado, ou trocado por outro, antes da resposta: a escolha é largada (como no p2Open). Sem resposta
 // em 30 s, vale como falha.
 p2Menu.state='loading';refreshProductMenuCells();
 const falhou='Não consegui ler as peças do código agora. Tente de novo.';
 const prazo=new AbortController(),timer=setTimeout(()=>prazo.abort(),30000);
 let plano=null,recusa='';
 try{
  const r=await fetch('/api/erp-local/products/'+encodeURIComponent(sku)+'/formato-composto',{headers:{Accept:'application/json'},signal:prazo.signal});
  plano=await r.json().catch(()=>null);
  if(!r.ok||!plano||!Array.isArray(plano.components))recusa=plano?.message||falhou;
  else recusa=plano.refusal||'';
 }catch(_){recusa=falhou;}
 finally{clearTimeout(timer);}
 if(p2Menu.campo!=='formato'||p2Menu.sku!==sku||p2Menu.state!=='loading'||editingProduct!==sku)return;
 p2Close(false);
 if(recusa){refreshProductMenuCells();message(recusa,true);return;}
 p2Formato={sku,version:plano.version,components:plano.components.map(c=>({sku:String(c.sku),quantity:String(c.quantity)}))};
 productEditTab='structure';render();
}
async function p2ChooseCor(sku,d,value){
 const atual=String(d.cor_id||''),novo=value===atual?null:value;
 const opt=p2Menu.opcoes.find(o=>o.value===value);
 p2Menu.escolha=novo===null?{text:'—',empty:true}:{text:opt?.label||'…'};
 p2Busy(true);
 try{
  const data=await rulesRequest('PUT',rulesUrl(sku),{cor_id:novo});productRulesData[sku]={state:'ok',data};productRulesChanged=true;
  message(data.cor?`Cor de ${data.sku_base}: ${data.cor}.`:`${data.sku_base} ficou sem cor.`);
 }catch(e){message(e.message,true);}
 // Fecha o menu: a caixa mostra o que o DaVinci tem (o novo, ou o anterior quando falhou).
 if(p2Menu.campo==='cor'&&p2Menu.sku===sku)p2Close(false);
 refreshProductMenuCells();refreshProductRulesCells();
}
// M-463: Tag de envio — como a Cor. Gravou, as tags são relidas: o estoque muda de tag na hora.
async function p2ChooseTagEnvio(sku,d,value){
 const novo=value===d.tag_envio?null:value;
 p2Menu.escolha={text:novo||'—',grey:!novo};
 p2Busy(true);
 try{
  const data=await rulesRequest('PUT',rulesUrl(sku),{tag_envio:novo});productRulesData[sku]={state:'ok',data};productRulesChanged=true;
  message(data.tag_envio?`Tag de envio de ${sku}: ${data.tag_envio}.`:`${sku} ficou sem Tag de envio.`);
  loadCatalogLists();
 }catch(e){message(e.message,true);}
 if(p2Menu.campo==='tag_envio'&&p2Menu.sku===sku)p2Close(false);
 refreshProductMenuCells();refreshProductRulesCells();
}
// M-211: Composição e Produto modelo — marcar outra troca; desmarcar a escolhida tira (a Composição volta
// à reconhecida pelo código, se houver). A composição só reconhecida, marcada de novo ou desmarcada, não
// grava nada. Grava na hora e fecha o menu: a caixa mostra o que o DaVinci tem (falhou: o que era).
async function p2ChoosePorCentro(campo,sku,d,value){
 const cfg=P2_POR_CENTRO[campo],atual=String(d[cfg.id]||''),escolhida=campo==='composicao'?d.composicao_origem==='escolhida':!!atual;
 if(value===atual&&!escolhida){p2Close();return;}
 const novo=value===atual?null:value,opt=p2Menu.opcoes.find(o=>o.value===value);
 p2Menu.escolha=novo===null?{text:campo==='composicao'?'…':'—',empty:true}:{text:opt?.label||'…'};
 p2Busy(true);
 try{
  const data=await rulesRequest('PUT',rulesUrl(sku),{[cfg.id]:novo});productRulesData[sku]={state:'ok',data};productRulesChanged=true;
  message(cfg.gravou(data));
 }catch(e){message(e.message,true);}
 if(p2Menu.campo===campo&&p2Menu.sku===sku)p2Close(false);
 refreshProductMenuCells();refreshProductRulesCells();
}
// M-533 (06/12/2026): Origem fiscal — escolha única: marcar outra troca e grava na hora (PUT só com origem_fiscal; o
// DaVinci registra no Histórico). A marcada não desmarca (todo produto tem origem): clicar nela só fecha o menu.
async function p2ChooseOrigem(sku,d,value){
 if(value===String(d.origem_fiscal??'')){p2Close();return;}
 const opt=p2Menu.opcoes.find(o=>o.value===value);
 p2Menu.escolha={text:opt?.label||value};
 p2Busy(true);
 try{
  const data=await rulesRequest('PUT',rulesUrl(sku),{origem_fiscal:value});productRulesData[sku]={state:'ok',data};productRulesChanged=true;
  message(`Origem fiscal de ${data.sku_base}: ${data.origem_fiscal_texto||data.origem_fiscal||opt?.label||value}.`);
 }catch(e){message(e.message,true);}
 if(p2Menu.campo==='origem_fiscal'&&p2Menu.sku===sku)p2Close(false);
 refreshProductMenuCells();refreshProductRulesCells();
}
// Condição (M-201): escolha única, como a Cor — marcar outra troca (condicao_ids com a escolhida);
// desmarcar a marcada deixa sem condição (no produto que ainda tem duas, de antes, a outra fica). Grava na
// hora e fecha o menu: a caixa mostra o que o DaVinci tem (a nova, ou a de antes quando falhou).
async function p2ChooseCondicao(sku,d,value){
 const antes=(d.condicao_ids||[]).map(String),desmarcar=antes.includes(value);
 const ficam=desmarcar?p2Menu.opcoes.filter(o=>o.value!==value&&antes.includes(o.value)):p2Menu.opcoes.filter(o=>o.value===value);
 p2Menu.escolha=ficam.length?{text:ficam.map(o=>o.label).join(', ')}:{text:'—',empty:true};p2Menu.aviso='';
 p2Busy(true);
 try{
  const data=await rulesRequest('PUT',rulesUrl(sku),desmarcar?{condicao_desmarcar:value}:{condicao_ids:[value]});
  productRulesData[sku]={state:'ok',data};productRulesChanged=true;
  const agora=Array.isArray(data.condicao_nomes)?data.condicao_nomes:[];
  message(agora.length?`Condição de ${data.sku_base}: ${agora.join(', ')}.`:`${data.sku_base} ficou sem condição.`);
 }catch(e){message(e.message,true);}
 if(p2Menu.campo==='condicao'&&p2Menu.sku===sku)p2Close(false);
 refreshProductMenuCells();refreshProductRulesCells();
}
// M-366 (03/12/2026): a aba Envio — uma linha por tag de Cadastros › Tag de envio, A–Z, com o saldo do código do
// número naquela tag (product-number.js), e o Total. A linha leva a tag (data-envio-tag) e o código exato dela
// (data-envio-sku; sem ele, o produto não tem a tag). Sem as tags (lendo ou com erro), só o Total, com "—".
const ENVIO_SALDOS=['estoque','reservado','disponivel'];
// O excluído não entra em grupo nenhum; aberto por ele ("Abrir produto"), valem os outros códigos do número.
const envioGrupo=p=>p2Grupo(p)||numeroTags().length&&produtosPorNumero().grupos.find(g=>g.kit===hasComposition(p)&&g.numero===numeroDoCodigo(p.sku))||null;
// 10/12/2026, Marco: o produto simples sem registro num armazém mostra 0 nele, não "—" (numeroZeraSemArmazem).
function envioSaldos(grupo){
 const s=grupo?numeroSaldos(grupo,stockShownSaldo):{},zeros=numeroZeraSemArmazem(grupo)?Object.fromEntries(numeroTags().map(t=>[t,NUMERO_SALDO_ZERO])):{};
 return {...zeros,...s.tags,'':s.total};
}
function productEnvio(product){
 const grupo=envioGrupo(product),saldos=envioSaldos(grupo),prioridade=envioPrioridade(product,grupo);
 // M-742: o 0 do Estoque no armazém que o Simples ainda não abriu é o botão da Entrada nele (p2StockAbre).
 const abre=tag=>tag&&grupo&&!grupo.tags[tag]?numeroAbreArmazem(grupo,tag):'';
 const numeros=tag=>ENVIO_SALDOS.map(k=>`<td data-envio-saldo="${k}">${k==='estoque'&&abre(tag)?p2StockAbre(abre(tag)):qty(saldos[tag]?.[k])}</td>`).join('');
 const linhas=numeroTags().map(tag=>{const c=grupo?.tags[tag];return `<tr data-envio-tag="${esc(tag)}"${c?` data-envio-sku="${esc(c.sku)}"`:''}><td>${esc(tag)}</td>${numeros(tag)}${envioPrioridadeCelula(tag,prioridade)}</tr>`;});
 return `${productTagEnvio(product)}<div class="p2-envio-faixa">${prioridade.livre?'<button type="button" class="p2-envio-link" data-regras-abrir>Regras de prioridade</button>':''}</div><div class="p2-envio-moldura"><table class="p2-envio"><thead><tr>${['Tag de envio','Estoque','Reservado','Disponível','Prioridade'].map(t=>`<th scope="col">${t}</th>`).join('')}</tr></thead><tbody>${linhas.join('')}</tbody><tfoot><tr data-envio-tag=""><td>Total</td>${numeros('')}<td>—</td></tr></tfoot></table></div>`;
}
// O lançamento e a atualização ao vivo trocam só os números, no lugar (stockPaintSkus).
function envioPintar(skus){
 const product=state.products.find(p=>p.sku===editingProduct),grupo=product&&envioGrupo(product);
 if(!grupo?.codigos.some(c=>skus.includes(c.sku)))return;
 const saldos=envioSaldos(grupo);
 for(const td of document.querySelectorAll('#product-edit-form [data-envio-saldo]')){
  const text=qty(saldos[td.parentElement.dataset.envioTag]?.[td.dataset.envioSaldo]);if(td.textContent!==text)td.textContent=text;
 }
}
// M-372 (03/12/2026): Prioridade — a ordem da tag na regra geral e, depois de " · ", a específica dela. As regras moram
// no DaVinci, pelo número (todas as tags; o kit mostra as da 1ª peça), e só mudam na janela "Regras de prioridade",
// que o link e a célula abrem. O "1º" é a tag que o robô da prioridade põe nos pedidos Em aberto, a mesma da lista;
// enquanto as regras não chegam, ou sem resposta, só ele aparece (envioLer), travado. Funciona no modo Consulta.
const P2_PRIORIDADE_TRAVAS={kit:'O kit segue a prioridade da 1ª peça',sem_outra_tag:'Só produto simples com o mesmo número em outra tag',so_admin:'Só o administrador altera.'};
// "sp", ".sp" ou "SP" → ".sp"; vazio ou null → "". Também na coluna Prioridade da lista (product-list.js).
const p2PrioridadeTag=v=>{const t=String(v??'').trim().toLowerCase().replace(/^\.+/,'');return t?'.'+t:'';};
// O "1º" do Envio: a tag marcada é a que algum código do número trouxer.
let envioLida={chave:null,tag:''};
function envioLer(skus){
 const lida=envioLida={chave:skus.join('|'),tag:''};if(!skus.length)return;
 fetch('/api/produto-regras/lista',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify({produtos:skus.map(sku=>({sku}))})})
  .then(r=>r.ok?r.json():Promise.reject(new Error(String(r.status))))
  .then(d=>{lida.tag=skus.map(sku=>p2PrioridadeTag(d.produtos[sku]?.prioridade_estoque)).find(Boolean)||'';if(envioLida===lida)refreshProductMenuCells();})
  .catch(()=>{});
}
let regrasLidas={codigo:null,estado:'',dados:null};
function regrasLer(codigo){
 const lida=regrasLidas={codigo,estado:'lendo',dados:null};
 regrasPedir(codigo).then(({dados=null})=>{Object.assign(lida,{estado:dados?'ok':'erro',dados});if(regrasLidas===lida)refreshProductMenuCells();});
}
function regrasEsquecer(){envioLida={chave:null,tag:''};regrasLidas={codigo:null,estado:'',dados:null};}
// Lê (sem corpo) ou grava. Nunca lança: status 0 = não se sabe (rede, 30 s, erro do servidor, resposta sem as regras).
async function regrasPedir(codigo,corpo){
 try{
  const r=await productUntil(fetch(`/api/produto-regras/${encodeURIComponent(codigo)}/prioridade-regras`,{method:corpo?'PUT':'GET',credentials:'same-origin',headers:{'Content-Type':'application/json',Accept:'application/json'},body:corpo&&JSON.stringify(corpo)}));
  const dados=await productUntil(r.json().catch(()=>null));
  if(r.ok&&['opcoes','geral','especificas'].every(k=>Array.isArray(dados?.[k])))return {status:r.status,dados};
  return r.ok||r.status>=500?{status:0}:{status:r.status,texto:p2RefusalText(dados)};
 }catch(_){return {status:0};}
}
// {dados, livre: a janela abre, dica: por que está travada}; sem as regras, `primeira` é a tag do "1º".
function envioPrioridade(product,grupo){
 const kit=product.kind==='kit',peca=kit&&(String(product.sku).includes('+')?String(product.sku).split('+')[0]:productStructureOf(product).components[0]?.sku);
 const dono=kit?produtosPorNumero().grupos.find(g=>!g.kit&&g.numero===numeroDoCodigo(peca)):grupo,skus=numeroTags().length&&dono?dono.codigos.map(c=>c.sku):[];
 if(envioLida.chave!==skus.join('|'))envioLer(skus);
 const codigo=peca||product.sku;if(regrasLidas.codigo!==codigo&&numeroTags().length)regrasLer(codigo); // sem as tags não há linha
 const {estado,dados}=regrasLidas;
 if(!dados)return {primeira:envioLida.tag,dica:estado==='erro'?P2_NAO_LEU:'Carregando…'};
 return {dados,livre:!kit&&dados.pode_editar===true,dica:P2_PRIORIDADE_TRAVAS[kit?'kit':dados.motivo]||''};
}
// A célula corta o que não cabe ("…"): com horário, a dica traz tudo.
function envioPrioridadeCelula(tag,{dados,livre,dica,primeira}){
 const ordem=dados?dados.geral.indexOf(tag)+1:+(tag===primeira),horas=(dados?.especificas||[]).filter(e=>e.tag===tag).map(regrasHoras);
 const junto=hora=>[ordem&&`${ordem}º`,hora].filter(Boolean).join(' · '),texto=junto(horas.length>1?`${horas.length} regras`:horas[0])||'—';
 const tudo=[horas.length&&junto(horas.join('\n')),dica].filter(Boolean).join('\n'),title=tudo?` title="${esc(tudo)}"`:'';
 if(!livre||!dados.opcoes.some(o=>o.tag===tag))return `<td class="is-travada"${title}>${esc(texto)}</td>`;
 return `<td><button type="button" class="p2-envio-prioridade" data-regras-abrir aria-haspopup="dialog"${title}>${esc(texto)}</button></td>`;
}
const REGRAS_DIAS=['Segunda','Terça','Quarta','Quinta','Sexta','Sábado','Domingo'];
// Como services/dias_semana.py: os sete, "Todos os dias"; 3 ou mais seguidos, "Seg a Sex"; o resto, "Seg, Qua e Sex".
function regrasDias(dias){
 const d=[...new Set(dias)].sort(),nomes=d.map(n=>REGRAS_DIAS[n].slice(0,3));
 if(d.length===7)return 'Todos os dias';
 if(d.length>2&&d.at(-1)-d[0]===d.length-1)return `${nomes[0]} a ${nomes.at(-1)}`;
 return nomes.join(', ').replace(/, (\S+)$/,' e $1')||'—';
}
const regrasHoras=e=>`${regrasDias(e.dias)} ${e.de}–${e.ate}`;
const regrasHora=v=>v.trim().replace(/^\d:/,'0$&'); // 8:00 → 08:00
// ─── A janela. Nada vai para o DaVinci antes do Fechar (ou do "Salvar"), num envio só, e só se algo mudou: trocar o 1º
// troca pedidos em minutos. regras = {sku, codigo, dialog, dados: as regras lidas, ordem: {tag: número}, especificas,
// menu: o aberto, erro, duvida: os envios sem resposta (podem ter entrado; até se saber, é mudança)}.
let regras=null,regrasAbrindo=false;
// {'.ci':1,'.sp':2} → ['.ci','.sp']; sem o 1º, ['','.sp'] (o 2º nunca sobe sozinho). E a volta.
function regrasLista(ordem){const tags=Object.keys(ordem).sort((a,b)=>ordem[a]-ordem[b]);return tags.length&&ordem[tags[0]]!==1?['',...tags]:tags;}
const regrasOrdem=lista=>Object.fromEntries(lista.map((tag,i)=>[tag,i+1]).filter(([tag])=>tag));
const regrasUma=e=>JSON.stringify([e.dias,e.de,e.ate,e.tag]);
const regrasTexto=r=>JSON.stringify([r.geral,r.especificas.map(regrasUma).sort()]);
const regrasTela=()=>({geral:regrasLista(regras.ordem),especificas:regras.especificas});
const regrasMudou=()=>!!regras&&(!!regras.duvida||regrasTexto(regrasTela())!==regrasTexto(regras.dados));
const regrasNoLugar=sku=>page==='products'&&editingProduct===sku&&productEditTab==='shipping';
async function regrasAbrir(){
 const sku=editingProduct,{codigo}=regrasLidas;
 if(regras||regrasAbrindo||productSaving)return;
 regrasAbrindo=true;productNoteDrop();
 const {dados}=await regrasPedir(codigo);
 regrasAbrindo=false;
 if(!regrasNoLugar(sku)||document.querySelector('dialog[open]'))return;
 if(!dados){productNote('Não consegui ler as regras agora. Tente de novo.',true);return;}
 regrasLidas={codigo,estado:'ok',dados};refreshProductMenuCells();
 if(!dados.pode_editar)return;
 const dialog=openProductDialog('p2-prioridade','Regras de prioridade','');
 regras={sku,codigo,dialog,dados,ordem:regrasOrdem(dados.geral),especificas:dados.especificas.map(e=>({...e})),menu:'',erro:'',duvida:null};
 let fora=false; // o aperto do mouse também foi no fundo (arrastar um texto até lá não é clicar fora)
 dialog.addEventListener('mousedown',e=>{fora=e.target===dialog;});
 dialog.addEventListener('click',e=>{
  const alvo=e.target.closest('[data-regra]');
  // O 2º clique do clique duplo cai na linha que subiu para o lugar da excluída.
  if(alvo){if(e.detail<2||!/^(excluir|incluir)/.test(alvo.dataset.regra))regrasClique(alvo.dataset.regra);}
  else if(regras?.menu){if(!e.target.closest('.p2-menu'))regrasMenuFechar();}
  else if(fora&&e.target===dialog)regrasSair();
 });
 dialog.addEventListener('input',e=>{const [campo,n]=(e.target.dataset.regra||'').split(':');if(['de','ate'].includes(campo))regras.especificas[n][campo]=regrasHora(e.target.value);});
 dialog.addEventListener('change',e=>{if(/^(de|ate):/.test(e.target.dataset.regra||''))e.target.value=regrasHora(e.target.value);});
 // O Esc é o do keydown, abaixo. Na pergunta "Salvar as alterações?", o navegador fecha as duas num Esc só: esta volta.
 dialog.addEventListener('cancel',e=>e.preventDefault());
 dialog.addEventListener('close',()=>{if(regras?.dialog===dialog){document.body.append(dialog);dialog.showModal();}});
 regrasPintar();
}
function regrasMenuFechar(){
 regras.menu='';regras.dialog.querySelector('.p2-menu')?.remove();regras.dialog.querySelector('[aria-expanded=true]')?.setAttribute('aria-expanded','false');
}
// `volta`: para onde o foco vai quando o que estava com ele sumiu (o menu fechou).
function regrasPintar(volta=''){
 const {sku,dialog,dados,ordem,especificas,menu,erro}=regras,foco=dialog.contains(document.activeElement)&&document.activeElement.dataset.regra;
 const opcao=(chave,texto,marcada,travada=false)=>`<label class="p2-menu-linha${travada?' is-info':''}"><input type="checkbox" data-regra="${esc(chave)}"${marcada?' checked':''}${travada?' disabled':''}><span>${esc(texto)}</span></label>`;
 const caixa=(chave,nome,texto,opcoes,alto='')=>`<button type="button" class="p2-envio-prioridade" data-regra="menu:${esc(chave)}" aria-haspopup="true" aria-expanded="${menu===chave}" aria-label="${esc(nome)}: ${esc(texto)}">${esc(texto)}</button>${menu===chave?`<div class="p2-menu" role="group" aria-label="${esc(nome)}">${alto}${opcoes.join('')}</div>`:''}`;
 const hora=(n,campo,nome)=>`<td><input class="p2-regras-hora" data-regra="${campo}:${n}" value="${esc(especificas[n][campo])}" maxlength="5" autocomplete="off" aria-label="${nome}"></td>`;
 const tabela=(tipo,titulos,linhas)=>`<div class="p2-envio-moldura"><table class="p2-envio" data-regras="${tipo}"><thead><tr>${titulos.map(t=>`<th scope="col"${t?'':' aria-label="Excluir"'}>${t}</th>`).join('')}</tr></thead><tbody>${linhas.join('')}</tbody></table></div>`;
 // Uma linha por tag de Cadastros e a das opções que saiu de lá. A que ficou sem produto ativo só se desmarca.
 const tags=[...new Set([...numeroTags(),...dados.opcoes.map(o=>o.tag)])].sort((a,b)=>a.localeCompare(b,'pt-BR'));
 const geral=tags.map(tag=>{
  const o=dados.opcoes.find(o=>o.tag===tag),n=ordem[tag];
  return `<tr data-regras-tag="${esc(tag)}"><td>${esc(tag)}</td><td>${qty(o?.disponivel)}</td>${!o||!o.ativo&&!n?'<td class="is-travada" title="Não troca pedido.">—</td>':`<td>${caixa('ordem:'+tag,'Ordem de '+tag,n?`${n}º`:'—',dados.opcoes.map((_,i)=>opcao(`ordem:${i+1}:${tag}`,`${i+1}º`,n===i+1,!o.ativo&&n!==i+1)))}</td>`}</tr>`;
 });
 const linhas=especificas.map((e,n)=>`<tr><td>${caixa('dias:'+n,'Dias da semana',regrasDias(e.dias),REGRAS_DIAS.map((dia,d)=>opcao(`dia:${n}:${d}`,dia,e.dias.includes(d))),`<div class="catalog-bar-menu-head"><button type="button" class="p2-envio-link" data-regra="todas:${n}">Marcar todas</button><span aria-hidden="true">·</span><button type="button" class="p2-envio-link" data-regra="limpar:${n}">Limpar</button></div>`)}</td>${hora(n,'de','Das')}${hora(n,'ate','Às')}<td>${caixa('tag:'+n,'Tag de envio',e.tag||'—',dados.opcoes.filter(o=>o.ativo).map(o=>opcao(`tag:${n}:${o.tag}`,o.tag,o.tag===e.tag)))}</td><td><button type="button" class="p2-estrutura-del" data-regra="excluir:${n}" title="Excluir" aria-label="Excluir">${icon('trash')}</button></td></tr>`);
 dialog.innerHTML=`<div class="p2-regras"><div class="p2-regras-topo"><h2>Regras de prioridade · ${esc(numeroEscrito(sku))}</h2><button type="button" class="secondary" data-regra="fechar">Fechar</button></div>${erro?`<p class="p2-dialog-error" role="alert">${esc(erro)}</p>`:''}<div class="p2-regras-titulo"><h3 class="product-group-title">REGRA GERAL</h3></div>${tabela('geral',['Tag de envio','Disponível','Ordem'],geral)}<div class="p2-regras-titulo"><h3 class="product-group-title">REGRAS ESPECÍFICAS</h3><button type="button" class="p2-envio-link" data-regra="incluir">+ Incluir</button></div>${tabela('especificas',['Dias da semana','Das','Às','Tag de envio',''],linhas.length?linhas:['<tr><td colspan="5">Nenhuma regra específica.</td></tr>'])}${dados.modo==='ativo'?'':'<p class="p2-regras-nota">Por enquanto vale só o 1º da regra geral.</p>'}</div>`;
 const achar=chave=>chave&&[...dialog.querySelectorAll('[data-regra]')].find(n=>n.dataset.regra===chave);
 if(foco)(achar(foco)||achar(volta))?.focus({preventScroll:true});
 dialog.querySelector('.p2-menu')?.scrollIntoView?.({block:'nearest'});
}
function regrasClique(chave){
 const r=regras,antes=r.menu,[acao,n,...resto]=chave.split(':'),tag=resto.join(':'),regra=r.especificas[n];
 if(acao==='fechar'){regrasSalvar();return;}
 if(acao==='de'||acao==='ate'){if(antes)regrasMenuFechar();return;}
 if(acao==='menu'){const menu=chave.slice(5);r.menu=menu===antes?'':menu;}
 else if(acao==='dia')regra.dias=regra.dias.includes(+tag)?regra.dias.filter(d=>d!==+tag):[...regra.dias,+tag].sort();
 else if(acao==='todas')regra.dias=REGRAS_DIAS.map((_,d)=>d);
 else if(acao==='limpar')regra.dias=[];
 else{
  r.menu='';
  if(acao==='ordem'){
   // Escolha única, e um número por tag: a que o tinha fica sem ordem.
   const marcar=r.ordem[tag]!==+n;
   for(const t in r.ordem)if(r.ordem[t]===+n)delete r.ordem[t];
   if(marcar)r.ordem[tag]=+n;
  }else if(acao==='tag')regra.tag=regra.tag===tag?null:tag;
  else if(acao==='excluir')r.especificas.splice(n,1);
  else if(acao==='incluir'){const [primeira]=regrasLista(r.ordem);r.especificas.push({id:null,dias:[0,1,2,3,4],de:'00:00',ate:'23:59',tag:r.dados.opcoes.some(o=>o.tag===primeira&&o.ativo)?primeira:null});}
 }
 regrasPintar('menu:'+antes);
}
function regrasErro(texto){Object.assign(regras,{erro:texto,menu:''});regrasPintar();regras.dialog.querySelector('[role=alert]').scrollIntoView?.({block:'nearest'});return false;}
function regrasFechar(){
 const r=regras;if(!r)return;regras=null;
 if(r.dialog.open&&r.dialog.close)r.dialog.close();r.dialog.remove();
 if(r.duvida)regrasEsquecer(); // não se sabe o que ficou gravado: relê
 refreshProductMenuCells();
}
// O Fechar e o "Salvar". true = fechou, sem nada por salvar; false = fica como está, com o motivo.
async function regrasSalvar(){
 if(productSaving)return false;
 if(!regrasMudou()){regrasFechar();return true;}
 const r=regras,tela=regrasTela();
 if(tela.geral[0]==='')return regrasErro('Falta o 1º na regra geral.');
 productSaving=r.dialog.inert=true;
 const erro=await regrasEnviar(r,tela);
 productSaving=r.dialog.inert=false;
 productRulesChanged=true; // com erro também: sem resposta, pode ter gravado; no 409, outra pessoa gravou
 if(erro)return regrasErro(erro);
 r.duvida=null;regrasFechar();productNote('Alterações salvas.');
 // Com o alto do cadastro fora da tela, o aviso fica no canto da tela.
 const aviso=document.getElementById('product-edit-aviso');if(aviso?.getBoundingClientRect().top<0)aviso.classList.add('is-solto');
 return true;
}
// Devolve o que mostrar em vermelho ('' = gravado).
async function regrasEnviar(r,tela){
 let {status,dados,texto}=await regrasPedir(r.codigo,{...tela,versao:r.dados.versao});
 if(!status){r.duvida=[...r.duvida||[],regrasTexto(tela)];return P2_SEM_RESPOSTA;}
 if(status===409){
  ({dados}=await regrasPedir(r.codigo));if(!dados)return P2_SEM_RESPOSTA;
  // O envio de antes, sem resposta, tinha entrado: o que está na tela é o que vale. Senão, outra pessoa mudou.
  const entrou=r.duvida?.includes(regrasTexto(dados));
  if(!entrou)regrasJuntar(r,dados);
  Object.assign(r,{dados,duvida:null});regrasLidas={codigo:r.codigo,estado:'ok',dados};
  return entrou&&!regrasMudou()?'':texto||P2_MUDOU;
 }
 if(!dados)return texto||(status===403?'Só o administrador altera.':'Não consegui gravar no DaVinci agora. Tente de novo.');
 regrasLidas={codigo:r.codigo,estado:'ok',dados};return '';
}
// 409: as regras relidas, com o que só a pessoa mexeu por cima. O que as duas mexeram mostra o gravado: o Fechar de
// novo nunca apaga o que ela não viu. O 1º e os seguintes são dois campos (como no DaVinci); a tag que saiu dos
// seguintes porque virou o 1º não conta como mexida neles, nem a geral que ficou vazia sem o 1º.
function regrasJuntar(r,lidas){
 const antes=r.dados,minhas=r.especificas,[um='',...demais]=regrasLista(r.ordem),[umAntes='',...demaisAntes]=antes.geral,[umLido='',...demaisLidos]=lidas.geral;
 const iguais=(lista,primeiro)=>String(lista)===String(demaisAntes.filter(t=>t!==primeiro));
 const primeira=umLido===umAntes?um:umLido,seguintes=!iguais(demais,um)&&(!umLido||iguais(demaisLidos,umLido))?demais:demaisLidos;
 r.ordem=regrasOrdem([primeira,...seguintes.filter(t=>t!==primeira)]);
 const de=(lista,id)=>lista.find(e=>e.id===id);
 // A que ninguém mais mexeu fica como a pessoa deixou (excluída, fora); a nova ou mexida por outra, como está gravada.
 const ficam=lidas.especificas.flatMap(e=>{const a=de(antes.especificas,e.id),minha=de(minhas,e.id);return !a||regrasUma(a)!==regrasUma(e)?[{...e}]:minha?[minha]:[];});
 r.especificas=[...ficam,...minhas.filter(e=>!e.id&&!ficam.some(f=>regrasUma(f)===regrasUma(e)))];
}
// Clicar fora, Esc ou voltar: com mudança, "Salvar as alterações?". true = a janela fechou.
async function regrasSair(){
 if(productAsking||productSaving)return false;
 if(!regrasMudou()){regrasFechar();return true;}
 productAsking=true;
 try{
  const resposta=await p2AskSave();
  if(resposta==='sim')return await regrasSalvar();
  if(resposta==='nao')regrasFechar();
  return resposta==='nao';
 }finally{productAsking=false;}
}
// Depois de cada desenho da tela (render, app.js): a janela só fica por cima da aba Envio do produto dela.
function regrasDesenho(){if(regras&&!regrasNoLugar(regras.sku))regrasFechar();}
document.addEventListener('click',e=>{if(e.target.closest?.('[data-regras-abrir]'))regrasAbrir();});
document.addEventListener('keydown',e=>{
 if(e.key!=='Escape'||!regras||document.getElementById('p2-sair'))return;
 e.preventDefault();if(regras.menu)regrasMenuFechar();else regrasSair();
});
function p2Choose(value){
 const campo=p2Menu.campo,sku=p2Menu.sku,d=productRulesData[sku]?.data;
 if(campo==='formato'){p2ChooseFormato(sku,value);return;}
 if(p2OnlyInform.has(campo))return;
 if(!campo||sku!==editingProduct||p2Menu.busy||p2Menu.state!=='ok'||!d?.pode_editar)return;
 if(campo==='cor')p2ChooseCor(sku,d,value);
 else if(campo==='tag_envio')p2ChooseTagEnvio(sku,d,value);
 else if(p2PorCentro(campo))p2ChoosePorCentro(campo,sku,d,value);
 else if(campo==='certificado')p2ChooseCertificado(sku,d,value);
 else if(campo==='condicao')p2ChooseCondicao(sku,d,value);
 else if(campo==='origem_fiscal')p2ChooseOrigem(sku,d,value);
 else if(campo==='centro_custo')p2ChooseCentro(sku,d,value);
 else if(campo==='categoria')p2ChooseCategoria(sku,value);
 else if(campo==='categoria_venda')p2ChooseVenda(sku,d,value);
}
document.addEventListener('click',e=>{
 const opt=e.target.closest?.('[data-p2-menu-opcao]');
 // O checkbox não muda sozinho: a marca segue o que foi gravado (o menu é redesenhado depois).
 if(opt){e.preventDefault();p2Choose(opt.dataset.p2MenuOpcao);return;}
 const box=e.target.closest?.('[data-p2-menu]');
 if(box){e.preventDefault();if(!box.disabled)p2Open(box.dataset.p2Menu);return;}
 if(p2Menu.campo&&!e.target.closest?.('[data-p2-menu-box],.p2-menu-cell')&&!p2Menu.busy)p2Close();
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&p2Menu.campo&&!p2Menu.busy&&!document.querySelector('dialog[open],[role=dialog].product-supplier-dialog'))p2Close();});
// M-109 (27/11/2026): o custo do cadastro (cost_price) no "Custo (R$)" do grupo VENDA (desde a M-122,
// depois da Condição), com vírgula e duas casas (630,00; sem custo = vazio; zero = 0,00). A aba Estoque saiu (Mínimo,
// Máximo, Crossdocking, Localização continuam guardados: o "Salvar produto" não manda essas chaves).
// Mesmas regras de edição do campo de antes: só leitura no modo Consulta; fora dele, vai só quando a
// pessoa mexe (productSavePayload), para as duas casas da tela nunca cortarem as outras.
const p2Money=v=>v===null||v===undefined||v===''?'':Number.isFinite(Number(v))?p2Num(Number(v)):String(v);
// M-125: Custo (R$) obrigatório (em branco ou zero = marcado vazio, com a dica enquanto vazio; M-141: sem borda vermelha).
// 11/12/2026: no kit o Custo é a soma das peças (cost_from_parts, custo_kit.py): só leitura, com a dica; muda
// mudando o custo da peça. Kit com peça sem custo continua com o custo dele, editável como antes.
const P2_CUSTO_DO_KIT='O custo do kit é a soma das peças (aba Estrutura). Para mudar, altere o custo da peça.';
function productCostCell(product,consulta){
 const soma=!!product.cost_from_parts,value=p2Money(product.cost_price),vazio=p2SemNumero(value),dica=soma?` title="${esc(P2_CUSTO_DO_KIT)}"`:vazio?` title="${esc(p2DicaBling())}"`:'';
 return `<label${dica}>Custo (R$) *<input name="cost_price" inputmode="decimal" autocomplete="off" maxlength="20" value="${esc(value)}" data-p2-conta="numero" data-p2-dica="${esc(p2DicaBling())}"${dica}${p2Marca(vazio)}${consulta||soma?' readonly':''}></label>`;
}
function productDetailsForm(){
 catalogListsAgora(); // M-366: as tags da aba Envio
 if(!ensureFullProduct(editingProduct))return `<section class="panel"><p class="source-line">Abrindo ${esc(editingProduct)}…</p></section>`;
 const salvo=state.products.find(p=>p.sku===editingProduct);
 if(!salvo)return '';
 // M-508: com a troca de Formato escolhida (e ainda não salva), a ficha mostra a aba Estrutura com as peças lidas do
 // código; é contra elas que o mexido na aba conta.
 const troca=p2FormatoDe(salvo.sku);
 const product=troca?{...salvo,structure:{version:troca.version,mode:'virtual',components:troca.components,expanded:troca.components,history:[]}}:salvo;
 productShown=product;
 const d=product.details||{},consulta=p2Travado(),kit=product.kind==='kit'||!!troca;
 // M-109: sem a aba Estoque. M-111: Estrutura só no produto composto.
 // M-358: Envio | Especificações (a antiga Características) | Estrutura, uma por vez. Abriria noutra: Envio.
 // M-533: + Fiscal, sempre a última (só abre ao clicar; a ficha continua abrindo na Envio).
 const menus=productMenuCells(product),tabs=[['shipping','Envio',()=>productShipping(menus)],['characteristics','Especificações',()=>productCharacteristics(product)],...(kit?[['structure','Estrutura',()=>productStructureEditor(product,consulta,menus.tipo_estoque)]]:[]),['fiscal','Fiscal',()=>productFiscal(cells)]];
 if(!tabs.some(([id])=>id===productEditTab))productEditTab='shipping';
 const cells={
  nome:`<label>Descrição *<input name="name" value="${esc(product.name??'')}" type="text" maxlength="120"></label>`,
  // M-366: o Código mostra o número (sem a tag); tudo que grava, copia ou liga usa o código aberto (data-sku).
  // M-595: obrigatório (" *" e a marca; o código aberto sempre tem).
  codigo:`<label>Código (SKU) *<input value="${esc(numeroEscrito(product.sku))}" disabled${p2Marca(p2EmBranco(numeroEscrito(product.sku)))}></label>${state.consulta?.active?'':'<button type="button" class="secondary" id="product-rename-open">Trocar código</button>'}`,
  situacao:`<label class="product-switch">Situação<span><input type="checkbox" name="status" value="active" ${d.status==='inactive'?'':'checked'}><i></i><small data-status-label>${d.status==='inactive'?'Inativo':'Ativado'}</small></span></label>`,
  // M-518/M-525: os interruptores do DaVinci, logo depois da Situação.
  compras:productSwitchCell(product,'compras'),
  vendas:productSwitchCell(product,'vendas'),
  ...productReferenceCells(product),
  ...productMeasureCells(product),
  ...productRulesCells(product),
  custo:productCostCell(product,consulta),
  ...menus,
 };
 // M-121/M-362: nenhum botão de salvar dentro do cadastro; o Fechar fica no canto superior direito da página
 // (applyBlingLayout, chrome.js), salva e volta à lista (productClose). No modo Consulta os campos continuam
 // travados (form.read-only) e ele só fecha.
 return panel(`Produto · ${esc(product.sku)}`,'',`<form id="product-edit-form" data-sku="${esc(product.sku)}"${consulta?' class="read-only"':''}><div class="product-head">${productHead(cells,product)}</div><div class="reference-tabs" role="tablist" aria-label="Dados do produto">${tabs.map(([id,label])=>`<button type="button" role="tab" data-product-edit-tab="${id}" aria-selected="${productEditTab===id}" class="${productEditTab===id?'active':''}">${label}</button>`).join('')}</div>${tabs.map(([id,,body])=>`<section data-product-section="${id}" ${productEditTab===id?'':'hidden'}>${body()}</section>`).join('')}</form>`);
}
// Abre o cadastro de um produto (o clique no nome da lista e o "Abrir produto" de outra tela).
function productEditOpen(sku){editingProduct=sku;productEditTab='shipping';productUnconfirmed=null;p2Formato=null;regrasEsquecer();productNoteDrop();for(const id in productMediaData)delete productMediaData[id];for(const k in productRulesData)delete productRulesData[k];for(const k in productQuadrosData)delete productQuadrosData[k];productAdSaving.clear();p2Close(false);render();document.getElementById('product-edit-form')?.scrollIntoView({behavior:'smooth'});}
// M-304 (02/12/2026): "Abrir produto" (Pedidos › Situações, Painel de Faturamento). O endereço #products/CÓDIGO
// (navigation.js) e a mensagem {tipo:'erp-abrir-produto', sku} da moldura do DaVinci (components/ErpTelas.vue)
// abrem o cadastro na aba Produtos, depois de a lista carregar, sem diferenciar maiúscula. Sem o código exato,
// o do mesmo código em outra tag (productOtherTag). Não achou: a lista, com o código na busca. Com mudança não
// salva no cadastro aberto, pergunta antes (M-362, productMayLeave): nada é descartado sem a pessoa dizer.
// O código sem a tag de envio, peça a peça (a regra do servidor, produto_regras.sku_base): dg1021.pi → dg1021.
const skuBasePecas=sku=>String(sku??'').split('+').map(skuBase).join('+');
// O código do pedido pode não estar no Estoque com a mesma tag: a regra da falta acha o produto pelo código sem
// a tag (o dg087.pi do pedido está no Estoque pelo dg087.ci) e a DUIMP e o NCM valem para o código em todas as
// tags. Abre esse: ativo antes de inativo, excluído não, A–Z.
function productOtherTag(list,sku){
 const base=skuBasePecas(sku);if(!base||base.split('+').some(p=>!p))return null;
 const ordem=p=>productStatusOf(p)==='active'?0:1;
 return list.filter(p=>productStatusOf(p)!=='deleted'&&skuBasePecas(p.sku)===base)
  .sort((a,b)=>ordem(a)-ordem(b)||String(a.sku).localeCompare(String(b.sku),'pt-BR'))[0]||null;
}
// M-258 (item 8 da M-304): quem só tem a Movimentação (acesso por tag, nivel.js) não abre o cadastro: nem
// pelo #products/CÓDIGO, nem pela mensagem erp-abrir-produto, nem pelo link. Com o nível ainda lendo, espera.
async function openProductBySku(sku){
 if(erpNivel==='movimentacao'||erpNivel==='nenhum')return;
 sku=String(sku??'').trim();if(!sku)return;
 // M-795: um produto pedido (endereço ou mensagem) vence a aba de entrada do Estoque (o Gerente não abre antes).
 if(typeof productsEntradaFeita==='function')productsEntradaFeita();
 for(let i=0;i<100&&!state;i++)await new Promise(r=>setTimeout(r,100));
 if(!state||erpNivel!=='completo')return;
 const list=state.products||[],alvo=sku.toLowerCase();
 const product=list.find(p=>p.sku===sku)||list.find(p=>String(p.sku).toLowerCase()===alvo)||productOtherTag(list,sku);
 if(editingProduct&&editingProduct!==product?.sku){
  while(productSaving)await new Promise(r=>setTimeout(r,100));
  const fails=productAutoFails;productBlur();if(productUnsaved()&&!await productMayLeave(false,fails))return;
 }
 // O mesmo produto já aberto nesta aba: fica como está (com o que a pessoa digitou); de outra página, só volta a ele.
 const naTela=page==='products'&&productsView==='products'&&!!document.getElementById('product-edit-form');
 page='products';productsView='products';
 if(product){if(editingProduct===product.sku){if(!naTela)render();return;}productEditOpen(product.sku);return;}
 editingProduct='';p2Close(false);catalogQuery=sku;catalogOffset=0;render();window.scrollTo(0,0);
}
// Um link "Abrir produto" (data-open-product="código"): dentro do DaVinci, a moldura troca para o Estoque e abre
// lá (como o "V 310306" abre o pedido, product-stock.js); no ERP aberto sozinho, abre aqui mesmo.
document.addEventListener('click',e=>{
 const link=e.target.closest('[data-open-product]');if(!link)return;e.preventDefault();
 const sku=String(link.dataset.openProduct||'');if(!sku)return;
 if(document.body.classList.contains('embedded')&&window.parent!==window){window.parent.postMessage({tipo:'erp-abrir-produto',sku},location.origin);return;}
 openProductBySku(sku);
});
// A moldura do DaVinci pede para abrir um produto nesta tela (só do próprio site e da janela em volta).
window.addEventListener('message',e=>{if(e.origin!==location.origin||e.source!==window.parent||e.data?.tipo!=='erp-abrir-produto')return;if(erpNivel==='movimentacao'||erpNivel==='nenhum')return;openProductBySku(String(e.data.sku||''));});
// M-358 (03/12/2026): mostra uma aba do cadastro e esconde as outras. Só a tela: nada é salvo, nada fecha e
// não conta como mudança.
function productTabShow(id){
 const form=document.getElementById('product-edit-form');if(!form?.querySelector(`[data-product-section="${id}"]`))return;
 productEditTab=id;
 for(const n of form.querySelectorAll('[data-product-section]'))n.hidden=n.dataset.productSection!==id;
 for(const b of form.querySelectorAll('[data-product-edit-tab]')){const active=b.dataset.productEditTab===id;b.classList.toggle('active',active);b.setAttribute('aria-selected',String(active));}
}
// M-358: erro em campo de aba escondida — quem mostra o erro chama antes a productTabOfError, que abre a aba do campo.
// Pela recusa ao salvar (o código do erro): as peças do kit e a Descrição curta. O número recusado é das peças só
// com os números do alto certos (o servidor os confere antes; casas e limite de core.number): os do alto estão
// sempre à vista e não mudam a aba.
const productTopNumbers={gross_weight_kg:3,width_cm:3,height_cm:3,length_cm:3,cost_price:4};
const productTopRefused=data=>Object.entries(productTopNumbers).some(([key,casas])=>{const v=data?.[key]??'',n=Number(v);return v!==''&&(!(n>=0&&n<=9999999)||Number(n.toFixed(casas))!==n);});
function productTabOfError(code,payload){
 code=String(code||'');
 if(code.startsWith('structure_')||(['invalid_number','invalid_precision'].includes(code)&&payload?.structure&&!productTopRefused(payload.data)))productTabShow('structure');
 else if(code==='rich_text')productTabShow('characteristics');
}
document.addEventListener('click',e=>{
 const edit=e.target.closest('[data-edit-product]'),tab=e.target.closest('[data-product-edit-tab]');
 if(edit)productEditOpen(edit.dataset.editProduct);
 if(tab)productTabShow(tab.dataset.productEditTab);
 if(e.target.closest('#product-edit-cancel')){productCloseAt=e.timeStamp;productClose();}
 if(e.target.closest('#product-rename-open'))openProductRename();
 if(e.target.closest('[data-rename-cancel]'))document.getElementById('product-rename-dialog')?.remove();
 if(e.target.closest('[data-rename-confirm]')){
  const dialog=document.getElementById('product-rename-dialog'),to=dialog.querySelector('[name=product_rename_to]').value.trim(),from=editingProduct;
  if(!to){message('Informe o código novo.',true);return;}
  dialog.remove();command('product.rename',{from,to}).then(done=>{if(done){editingProduct=to;if(productDraft?.sku===from)productDraft.sku=to;render();}});
 }
});
function openProductRename(){
 const form=document.getElementById('product-edit-form');if(!form||document.getElementById('product-rename-dialog'))return;
 const dialog=document.createElement('dialog');dialog.id='product-rename-dialog';dialog.className='product-supplier-dialog';dialog.setAttribute('aria-label','Trocar código do produto');
 dialog.innerHTML=`<h2>Trocar código de ${esc(editingProduct)}</h2><p>É o mesmo produto: saldo, histórico, kits que o usam e vínculos passam para o código novo. Pedidos já registrados mantêm o código da venda, e o DaVinci recebe o código novo pelo aviso de produto.</p><label>Código novo<input name="product_rename_to" maxlength="100" required></label><div class="form-footer"><button type="button" class="secondary" data-rename-cancel>Cancelar</button><button type="button" data-rename-confirm>Trocar código</button></div>`;
 form.append(dialog);if(dialog.showModal)dialog.showModal();else dialog.setAttribute('open','');
}
// M-70 (26/11/2026): SALVAR parte do produto como ele foi CARREGADO e troca só o que a tela mostra.
// O que o cadastro tem e a tela não mostra (unidade, GTIN, medidas e peso fora da tela) volta
// exatamente com o valor carregado, nas mesmas chaves que a tela sempre mandou (productSaveKeys;
// condição, marca, voltagem, departamento, volumes e peso líquido saíram na M-488, ver abaixo).
// Também não vão:
//  - o preço de venda: o servidor mantém o gravado. Reenviar a cópia da tela desfaria um "Novo
//    preço" da Configuração em massa, que muda o preço sem mudar a versão do cadastro;
//  - Tributação (NCM…), Fornecedores e Imagens: têm versão própria e não têm tela aqui;
//  - a Categoria: desde a M-73 ela troca no menu da linha 2, na hora, pela rota do "Alterar
//    categoria" (o select de Características saiu). O "Salvar produto" nunca manda categoria, para
//    não gravar a carregada por cima da que o menu acabou de trocar;
//  - Tipo e Estrutura: só quando a tela tem o campo e ele mudou.
// M-109/M-110 (27/11/2026): também não vão Mínimo, Máximo, Crossdocking, Localização, Código DUN,
// Descrição complementar, Link Externo, Vídeo, Observações e Tags (saíram da tela; chave ausente = o
// servidor mantém o guardado, e "" ou null apagaria). Nem a descrição antiga (o servidor refaria a
// complementar a partir dela). O custo vai só quando a pessoa mexe no Custo (R$).
// M-488 (05/12/2026): os 23 campos que a ficha não mostra saíram do cadastro (marca, produção, validade,
// departamento, peso líquido, itens por caixa, volumes, unidade das medidas, frete grátis, condição,
// voltagem…): não vão mais. Volta só o que o cadastro ainda tem.
const productSaveKeys=['unit','status','gross_weight_kg','gtin','gtin_tax','width_cm','height_cm','length_cm','short_description_html'];
function productSavePayload(product,form){
 const values=new FormData(form),loaded=product.details||{},data={},has=name=>!!form.querySelector(`[name="${name}"]`);
 for(const key of productSaveKeys)if(loaded[key]!==undefined&&!(product.kind==='kit'&&productMeasures.some(m=>m[1]===key)))data[key]=loaded[key];
 data.name=values.get('name');
 if(has('status'))data.status=values.get('status')?'active':'inactive';
 const cost=form.querySelector('[name=cost_price]');
 if(cost&&productNumberMoved(cost)){
  const typed=p2Decimal(cost.value);
  // M-362: apagado também é recusado — o ERP não apaga custo, e fechar diria que salvou.
  if(!/^\d+(\.\d+)?$/.test(typed))throw new Error('Custo (R$) inválido: use um número, ex.: 630,00.');
  data.cost_price=typed;
 }
 Object.assign(data,readProductCharacteristics(form));
 // M-72: medida mexida vai (apagada = sem medida); a não mexida fica com o valor carregado.
 for(const [,name,label] of product.kind==='kit'?[]:productMeasures){
  const input=form.querySelector(`[name="${name}"]`);if(!input||!productNumberMoved(input))continue;
  // M-362: sem o botão de enviar, é aqui que se recusa o que não é número (o campo o devolve vazio, e vazio apagaria a medida).
  if(input.validity?.badInput)throw new Error(`${label}: use um número, ex.: 16,00.`);
  const typed=input.value.trim();data[name]=typed===''?null:typed;
 }
 const payload={sku:product.sku,version:product.details?.version||0,data},structure=productStructureOf(product);
 const components=productParts(form);
 if(components&&structureSignature(components)!==structureSignature(structure.components)){
  if(product.kind==='kit'&&!components.length)throw Object.assign(new Error('O produto composto precisa de pelo menos uma peça.'),{code:'structure_items'});
  const bad=components.find(c=>!(Number(c.quantity)>0));
  if(bad)throw Object.assign(new Error(`Qtde inválida em ${bad.sku}: use um número maior que zero, ex.: 1,00.`),{code:'structure_items'});
  // O motivo é pedido na janela ao salvar (o servidor o exige).
  payload.structure={version:structure.version,components,reason:''};
 }
 // M-366 (03/12/2026): valem para todas as tags só os campos que a pessoa mexeu (as peças do kit, não). O que foi num
 // envio sem resposta e voltou ao que era não entra.
 const todas=productChanges(form,null).filter(f=>f!=='structure'&&f!=='formato');if(todas.length)payload.todas_as_tags=todas;
 if(has('product_type')){const productType=values.get('product_type');if(productType&&productType!==(product.kind==='service'?'service':'product'))payload.type=productType;}
 return payload;
}
// M-362 (03/12/2026, dono: "ao fechar o sistema salva as alterações"): saíram "Salvar produto" e "Salvar
// alterações do produto". O Fechar (canto superior direito) salva o que mudou, uma vez só, e volta à lista.
// MUDANÇA = campo ou peça diferente do mostrado ao abrir (número como número; Descrição curta, só se digitada),
// pelos nomes do servidor. O que grava sozinho não entra.
let productShown=null;       // o produto como está desenhado no cadastro
let productDraft=null;       // o que a pessoa mexeu, guardado enquanto a tela é redesenhada
let productUnconfirmed=null; // {payload, moved}: o envio que ficou sem resposta; o próximo Fechar repete o mesmo
let productSaving=false;     // Fechar em andamento: outro clique não faz nada
let productAsking=false;     // a janela "Salvar as alterações?" está aberta
let productAutoFrom=null;    // as falhas do que grava sozinho quando a pessoa apertou o mouse no Fechar ou numa saída
let productCloseAt=-1e9;     // quando clicaram no Fechar (navigation.js: o 2º clique do clique duplo)
const P2_MUDOU='O produto mudou. Confira e clique em Fechar de novo.',P2_SEM_RESPOSTA='Não deu para confirmar. Clique em Fechar de novo.';
const productForm=()=>{const form=document.getElementById('product-edit-form');return form&&form.dataset.sku===editingProduct?form:null;};
const productNumberOf=text=>{const t=p2Decimal(text);return t===''?null:Number(t);};
const productNumberMoved=input=>!!input.validity?.badInput||!Object.is(productNumberOf(input.value),productNumberOf(input.defaultValue));
const productParts=form=>{const section=form.querySelector('[data-product-section=structure]');return section&&[...section.querySelectorAll('[data-p2-estrutura-linha]')].map(r=>({sku:r.querySelector('[name=sku]').value,quantity:p2RowQuantity(r)}));};
// O envio sem resposta do produto aberto. Até se saber se ele entrou, o que foi nele continua sendo mudança, mesmo
// de volta ao que era: se entrou, o gravado é o enviado, e não o que a tela mostrava antes.
const productDoubt=()=>productUnconfirmed?.payload.sku===editingProduct?productUnconfirmed:null;
// A Descrição curta limpa, como o editor a devolve; sem texto nem tabela, vazia (o navegador deixa um <br>).
function productHtml(html){const box=document.createElement('div');box.innerHTML=cleanRichHtml(html);return box.textContent.trim()||box.querySelector('table,hr')?cleanRichHtml(box.innerHTML):'';}
function productChanges(form=productForm(),duvida=productDoubt()){
 if(!form||!productShown||form.dataset.encerrado||p2Travado())return [];
 const campo=name=>form.querySelector(`[name="${name}"]`),name=campo('name'),status=campo('status'),cost=campo('cost_price'),parts=productParts(form),moved=[];
 if(name&&name.value.trim()!==name.defaultValue.trim())moved.push('name');
 if(status&&status.checked!==status.defaultChecked)moved.push('status');
 if(cost&&productNumberMoved(cost))moved.push('cost_price');
 for(const [,key] of productMeasures)if(campo(key)&&productNumberMoved(campo(key)))moved.push(key);
 if(form.querySelector('[data-rich-editor=short_description_html]')?.dataset.digitado&&productHtml(readRichEditor('short_description_html'))!==productHtml(productShown.details?.short_description_html))moved.push('short_description_html');
 if(parts&&structureSignature(parts)!==structureSignature(productStructureOf(productShown).components))moved.push('structure');
 if(p2FormatoDe(productShown.sku))moved.push('formato'); // M-508: a troca de Simples para Composto, por salvar
 return [...new Set([...moved,...duvida?.moved||[]])];
}
// Com o cadastro se abrindo de novo ("Abrindo…"), o digitado está guardado e continua sendo mudança.
// M-372: e o mexido na janela "Regras de prioridade" (só para sair: não é mudança do cadastro).
const productUnsaved=()=>page==='products'&&(p2Dirty()||!!productDraft||regrasMudou());
// O campo que grava sozinho grava ao sair da caixa: quem sai sem clicar (voltar, F5) sai dela antes.
function productBlur(){const a=document.activeElement;if(a?.closest?.('#product-edit-form'))a.blur();}
// Todo desenho da tela (render, app.js) refaz o cadastro: o mexido é guardado antes e posto de volta depois.
// O não mexido pega o valor novo. As peças voltam pelo código: as de outra pessoa ficam.
function productDraftTake(){
 productVideoTake();
 const form=productForm(),moved=productChanges(form);
 if(!form){if(productDraft?.sku!==editingProduct)productDraft=null;return;}
 if(!moved.length){productDraft=null;return;}
 const draft={sku:editingProduct,valores:{}};
 for(const key of moved){const input=form.querySelector(`[name="${key}"]`);if(input&&!input.validity?.badInput)draft.valores[key]=input.type==='checkbox'?input.checked:input.value;}
 if(moved.includes('short_description_html')){const source=form.querySelector('[data-rich-source]');draft.descricao={html:readRichEditor('short_description_html'),fonte:!source.hidden};}
 if(moved.includes('structure')){
  // As peças de um envio sem resposta contam como as de antes: podem ter entrado.
  const enviadas=productDoubt()?.payload.structure?.components||[],antes=[...new Set([...productStructureOf(productShown).components,...enviadas].map(c=>c.sku))];
  const linhas=[...form.querySelectorAll('[data-p2-estrutura-linha]')].map(r=>{const q=r.querySelector('[name=quantity]'),sku=r.querySelector('[name=sku]').value;return {sku,nova:!!r.querySelector('select[name=sku]'),quantidade:r.dataset.quantidade,texto:q.value,mexida:q.value.trim()!==q.defaultValue.trim()||enviadas.some(c=>c.sku===sku&&Number(c.quantity)!==Number(p2RowQuantity(r)))};});
  draft.pecas={antes,tiradas:antes.filter(sku=>!linhas.some(l=>!l.nova&&l.sku===sku)),linhas:linhas.filter(l=>l.nova||l.mexida)};
 }
 productDraft=draft;
}
function productDraftPut(){
 productVideoPut();
 if(page!=='products'||!editingProduct)productNoteDrop();
 const form=productForm(),draft=productDraft;if(!form||!draft)return;
 productDraft=null;
 for(const [key,value] of Object.entries(draft.valores)){
  const input=form.querySelector(`[name="${key}"]`);if(!input)continue;
  if(input.type==='checkbox'){input.checked=value;productStatusLabel(input);}else{input.value=value;p2Remarcar(input);}
 }
 const editor=form.querySelector('[data-rich-editor=short_description_html]');
 if(draft.descricao&&editor){
  const body=editor.querySelector('[data-rich-body]'),source=editor.querySelector('[data-rich-source]');
  body.innerHTML=source.value=draft.descricao.html;source.hidden=!draft.descricao.fonte;body.hidden=draft.descricao.fonte;editor.dataset.digitado='true';updateRichCount(editor);
 }
 const section=form.querySelector('[data-product-section=structure]'),body=section?.querySelector('[data-p2-estrutura-linhas]');
 if(!draft.pecas||!body)return;
 const linha=sku=>[...body.children].find(r=>!r.querySelector('select[name=sku]')&&r.querySelector('[name=sku]').value===sku);
 for(const sku of draft.pecas.tiradas)linha(sku)?.remove();
 for(const p of draft.pecas.linhas){
  // A peça nova que outra pessoa também já incluiu fica uma só, com a Qtde digitada aqui.
  let row=p.nova&&draft.pecas.antes.includes(p.sku)?null:linha(p.sku);
  if(!row){body.insertAdjacentHTML('beforeend',p2StructureRow({sku:p.sku,quantity:p.quantidade},body.children.length,false,true));row=body.lastElementChild;}
  row.querySelector('[name=quantity]').value=p.texto;
 }
 p2StructureRecalc(section);
}
// O aviso sob o Fechar: o erro em vermelho, até a próxima tentativa; "Alterações salvas." em verde, some sozinho.
let productNoteTimer=0;
function productNote(text,error=false){
 clearTimeout(productNoteTimer);document.getElementById('product-edit-aviso')?.remove();
 const host=document.querySelector('header .header-actions');if(!host)return;
 host.classList.toggle('com-aviso',!!text);if(!text)return;
 host.insertAdjacentHTML('beforeend',`<p id="product-edit-aviso" role="${error?'alert':'status'}"${error?' class="error"':''}>${esc(text)}</p>`);
 if(error)document.getElementById('product-edit-aviso').scrollIntoView?.({block:'nearest'});else productNoteTimer=setTimeout(()=>productNote(''),4000);
}
// O erro é do cadastro aberto: não vai junto para outra tela nem para outro produto.
function productNoteDrop(){if(document.querySelector('#product-edit-aviso.error'))productNote('');}
// M-508 (revisão, 05/12/2026): `formato` = o product.to_kit já gravou e só o resto foi recusado (productPost).
const P2_FORMATO_FICOU=' Só o Formato Composto foi salvo.';
function productRefused(text,formato=false){productNote(text+(formato?P2_FORMATO_FICOU:' Nada foi salvo.'),true);return false;}
function productClosed(){editingProduct='';productDraft=productUnconfirmed=p2Formato=null;p2Close(false);render();}
// O que não responde não prende a tela: passado o prazo, vale como sem resposta.
function productUntil(sent,ms=30000){let timer;return Promise.race([sent,new Promise((_,no)=>{timer=setTimeout(()=>no(new Error(P2_SEM_RESPOSTA)),ms);})]).finally(()=>clearTimeout(timer));}
// Relê o produto: o inteiro vem antes do /state, para o cadastro não passar pelo "Abrindo…".
async function productReread(sku){
 try{const r=await productUntil(fetch('/api/erp-local/products/'+encodeURIComponent(sku)+'/full')),full=r.ok?await r.json():null;if(full?.sku===sku)fullProducts[sku]={at:Date.now(),data:full};}catch(_){/* o /state decide */}
 try{await productUntil(refresh());}catch(_){return false;}
 return productOpened(sku);
}
async function productOpened(sku){
 for(let i=0;i<100&&!productForm()&&editingProduct===sku&&state.products.some(p=>p.sku===sku);i++)await new Promise(r=>setTimeout(r,100));
 return !!productForm();
}
// As falhas do que grava sozinho ANTES desta saída: o aperto do mouse tira o campo do foco, e é aí que ele grava.
function productAutoMark(){const fails=productAutoFrom??productAutoFails;productAutoFrom=null;return fails;}
// O Fechar. `ficar`: salva e continua no cadastro (o "Salvar" da janela, na Categoria).
// Devolve true quando não sobrou nada por salvar (fechado); false = fica como está, com o digitado.
async function productClose(ficar=false,fails=productAutoMark()){
 if(productSaving)return false;
 productSaving=true;productNote('');
 try{
  productBlur();
  try{while(productAutoPending.size)await productUntil(Promise.allSettled([...productAutoPending]));}
  catch(error){productAutoPending.clear();productNote(error.message,true);return false;}
  if(productAutoFails!==fails)return false;
  for(let i=0;busy&&i<300;i++)await new Promise(r=>setTimeout(r,100)); // outra operação da tela (Trocar código)
  const sku=editingProduct;
  if(productDraft&&!productForm()&&!await productOpened(sku)){productNote(P2_SEM_RESPOSTA,true);return false;}
  // O envio anterior ficou sem resposta e a pessoa mexeu depois: antes de mais nada, vê se ele entrou.
  // Não entrou: envia o de agora mesmo se for o de antes do envio — a versão nova recusa o velho que chegar atrasado.
  const duvida=productDoubt(),repetir=duvida&&productSameSend(duvida.payload)?duvida.payload:null;
  if(duvida&&!repetir){
   if(!await productReread(sku)){productNote(P2_SEM_RESPOSTA,true);return false;}
   if((productShown.details?.version||0)!==duvida.payload.version){
    productUnconfirmed=null;
    if(!p2Dirty())return await productSaved(sku,ficar);
    productNote(P2_MUDOU,true);return false;
   }
  }
  if(p2Dirty())return await productSend(sku,ficar,repetir);
  if(!ficar)productClosed();
  return true;
 }finally{productSaving=false;}
}
// O mesmo envio de antes (o motivo das peças já foi dado: não entra na conta).
function productSameSend(sent){
 const sem=p=>JSON.stringify({...p,structure:p.structure&&{...p.structure,reason:''}});
 try{return sem(productSavePayload(productShown,productForm()))===sem(sent);}catch(_){return false;}
}
async function productSend(sku,ficar,repetir){
 if(document.getElementById('product-rename-dialog'))return productRefused('Conclua a edição aberta antes de salvar o produto.');
 const form=productForm(),name=form.querySelector('[name=name]').value.trim(),moved=productChanges();
 if(!name||[...name].length>120)return productRefused('Preencha a descrição (até 120 caracteres).');
 // M-508: com o Formato trocado para Composto, quem grava é o product.to_kit (productConvert). M-508 (revisão): também
 // quando o Fechar repete o envio sem resposta de antes — o product.to_kit vai primeiro e o repetido, depois.
 if(moved.includes('formato'))return productConvert(sku,ficar,form,moved,repetir);
 let payload=repetir;
 if(!payload){
  try{payload=productSavePayload(productShown,form);}catch(error){productTabOfError(error.code);return productRefused(error.message);}
  if(payload.structure){const reason=await p2AskStructureReason();if(reason===null)return false;payload.structure.reason=reason;}
 }
 return productPost(sku,ficar,form,payload,moved);
}
// M-508 (05/12/2026): o Fechar com o Formato trocado para Composto. Antes de tudo, product.to_kit com as peças da aba
// Estrutura (só o administrador; o motivo "Troca de Formato pela ficha" é o servidor que grava no histórico da
// estrutura); o salvar comum (product.update) continua sem aceitar kit e leva depois só o resto que mudou, sem peças.
// Recusou: a frase do servidor e o Formato volta a Simples (o resto continua na tela, por salvar). Sem resposta: fica
// como está e o próximo Fechar repete o mesmo envio (commandSend, a mesma chave: nada grava duas vezes).
// M-508 (revisão, 05/12/2026): `repetir` = o product.update que ficou sem resposta num Fechar de antes (productClose):
// vai igual, com a mesma chave, depois do product.to_kit (se tinha entrado, o servidor só responde de novo). E o resto
// recusado depois do product.to_kit gravado não diz "Nada foi salvo.": a ficha relê o produto, já Composto (productPost).
async function productConvert(sku,ficar,form,moved,repetir){
 const troca=p2FormatoDe(sku),parts=productParts(form)||[];
 const fica=troca.components.find(c=>!parts.some(p=>p.sku===c.sku));
 if(fica){productTabShow('structure');return productRefused(`A peça ${fica.sku} do código precisa ficar na Estrutura.`);}
 if(!parts.length){productTabShow('structure');return productRefused('O produto composto precisa de pelo menos uma peça.');}
 const bad=parts.find(c=>!(Number(c.quantity)>0));
 if(bad){productTabShow('structure');return productRefused(`Qtde inválida em ${bad.sku}: use um número maior que zero, ex.: 1,00.`);}
 const outros=moved.filter(f=>f!=='formato'&&f!=='structure');let payload=repetir||null;
 if(!payload&&outros.length){
  // This update runs after conversion: its saved real measures already belong to the structure.
  try{payload=productSavePayload({...productShown,kind:'kit'},form);}catch(error){productTabOfError(error.code);return productRefused(error.message);}
  delete payload.structure;
 }
 if(busy){productNote(P2_SEM_RESPOSTA,true);return false;}
 const prazo=new AbortController(),timer=setTimeout(()=>prazo.abort(),30000);let status=0,result={};
 busy=true;content.classList.add('busy');form.inert=true;
 try{const answer=await commandSend('product.to_kit',{sku,version:troca.version,components:parts},prazo.signal);status=answer.response.status;result=answer.result||{};}
 catch(error){status=error.status>=400&&error.status<500?error.status:0;}
 finally{clearTimeout(timer);busy=false;content.classList.remove('busy');form.inert=false;}
 if(status>=200&&status<300){p2Formato=null;return payload?productPost(sku,ficar,form,payload,outros,true):productSaved(sku,ficar);}
 if(status<400||status>=500){productNote(P2_SEM_RESPOSTA,true);return false;}
 p2Formato=null;render();
 productNote(status===403?'Só o administrador altera.':result.code==='consulta'?'Somente consulta.':result.message||'Confira os campos da operação.',true);
 return false;
}
// M-508 (revisão): `formato` = o product.to_kit acabou de gravar (productConvert). Se o resto não for, o produto já é
// Composto: a ficha relê (o Formato e a aba Estrutura do gravado; o digitado fica) e o aviso diz que o Formato ficou.
async function productPost(sku,ficar,form,payload,moved,formato=false){
 if(busy){productNote(P2_SEM_RESPOSTA,true);return false;}
 // Nada é digitado durante o envio; sem resposta em 30 s, a mesma chave deixa repetir sem gravar duas vezes.
 const prazo=new AbortController(),timer=setTimeout(()=>prazo.abort(),30000);let status=0,result={};
 busy=true;content.classList.add('busy');form.inert=true;
 try{const answer=await commandSend('product.update',payload,prazo.signal);status=answer.response.status;result=answer.result||{};}
 catch(error){status=error.status>=400&&error.status<500?error.status:0;}
 finally{clearTimeout(timer);busy=false;content.classList.remove('busy');form.inert=false;}
 if(status>=200&&status<300)return productSaved(sku,ficar);
 // Sem resposta depois do Formato gravado: relê sem esperar (a rede pode estar fora) e diz que o Formato ficou.
 if(status<400||status>=500){productUnconfirmed={payload,moved};if(formato)productReread(sku);productNote(P2_SEM_RESPOSTA+(formato?' O Formato Composto já foi salvo.':''),true);return false;}
 if(['product_conflict','structure_version'].includes(result.code)){
  // Outra pessoa salvou no meio: relê (o mexido continua na tela). Era depois de um envio sem resposta e o produto
  // já tem o que está na tela: estava salvo.
  const duvida=productDoubt(),releu=await productReread(sku);
  if(releu)productUnconfirmed=null;
  if(releu&&duvida&&!p2Dirty())return productSaved(sku,ficar);
  productTabOfError(result.code,payload);return productRefused(P2_MUDOU,formato);
 }
 productUnconfirmed=null;if(formato)await productReread(sku);productTabOfError(result.code,payload);
 if(status===403)return productRefused('Só o administrador altera.',formato);
 if(result.code==='consulta')return productRefused('Somente consulta.',formato);
 if(result.code==='invalid_field'&&/^Preencha nome\b/.test(result.message))return productRefused('Preencha a descrição (até 120 caracteres).',formato);
 return productRefused(result.message||'Confira os campos da operação.',formato);
}
async function productSaved(sku,ficar){
 productUnconfirmed=productDraft=p2Formato=null;notice.hidden=true;
 const form=productForm();if(form){form.dataset.encerrado='1';form.inert=true;}
 // Não releu: fecha (o cadastro mostraria o de antes) e o próximo abrir pede o produto inteiro de novo.
 if(!ficar||!await productReread(sku)){
  editingProduct='';p2Close(false);
  await productUntil(refresh()).catch(()=>{const p=state.products.find(p=>p.sku===sku);if(p)p.light=true;render();});
 }
 productNote('Alterações salvas.');return true;
}
// As outras saídas (voltar, menu e abas do ERP, abrir outro produto) e a troca de Categoria, com
// mudança: "Salvar as alterações?". true = pode seguir (salvou, ou a pessoa disse que não salva).
function p2AskSave(){
 return new Promise(resolve=>{
  const dialog=openProductDialog('p2-sair','Salvar as alterações?','<div class="form-footer"><button type="button" class="secondary" data-p2-sair="">Cancelar</button><button type="button" class="secondary" data-p2-sair="nao">Não salvar</button><button type="button" data-p2-sair="sim">Salvar</button></div>');
  let done=false;
  const end=v=>{if(done)return;done=true;resolve(v);if(dialog.isConnected){if(dialog.open&&dialog.close)dialog.close();else dialog.remove();}};
  dialog.addEventListener('click',e=>{const b=e.target.closest('[data-p2-sair]');if(b)end(b.dataset.p2Sair);});
  dialog.addEventListener('close',()=>end(''));
 });
}
async function productMayLeave(ficar=false,fails=productAutoMark()){
 if(productAsking||productSaving)return false;
 productAsking=true;
 try{
  const answer=await p2AskSave();
  const janela=!!regras;
  if(answer==='sim'&&janela&&!await regrasSalvar())return false;
  if(answer==='sim')return janela&&!productUnsaved()||await productClose(ficar,fails);
  if(answer!=='nao')return false;
  regrasFechar();
  const form=productForm();if(form)form.dataset.encerrado='1';
  // M-508: "Não salvar" desfaz também a troca de Formato escolhida (nada foi gravado).
  productDraft=productUnconfirmed=p2Formato=null;productNote('');render();return true;
 }finally{productAsking=false;}
}
// Os cliques que tiram o cadastro da tela: com mudança, param aqui e, se a pessoa seguir, são repetidos.
const productExits='[data-page]:not([data-page=products]),[data-menu-target]:not([data-menu-target=products]),[data-products-view],[data-edit-product],[data-stock-product],[data-open-order]';
document.addEventListener('pointerdown',e=>{productAutoFrom=e.target.closest?.('#product-edit-cancel,#back,'+productExits)?productAutoFails:null;},true);
document.addEventListener('keydown',()=>{productAutoFrom=null;},true);
document.addEventListener('click',e=>{
 const target=e.target.closest?.(productExits);if(!target||target.disabled||!productUnsaved())return;
 // Dentro do DaVinci o pedido abre em outra tela e o cadastro continua aqui, como está.
 if(target.matches('[data-open-order]')&&document.body.classList.contains('embedded')&&window.parent!==window)return;
 e.preventDefault();e.stopImmediatePropagation();closeTopMenus();
 productMayLeave().then(go=>{
  if(!go)return;
  const solto=!target.isConnected;if(solto){target.hidden=true;document.body.append(target);}
  target.click();if(solto)target.remove();
 });
},true);
// F5, fechar a aba ou sair do DaVinci: o aviso do navegador.
window.addEventListener('beforeunload',e=>{
 productBlur();
 if(p2Dirty()||productDraft||regrasMudou()||editingProduct&&productAutoPending.size){e.preventDefault();e.returnValue='';}
});
// Enter numa caixa não salva nem fecha.
document.addEventListener('submit',e=>{if(e.target.getAttribute('id')==='product-edit-form')e.preventDefault();});
