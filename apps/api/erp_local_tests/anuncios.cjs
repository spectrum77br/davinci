// M-162/M-163 (Produtos 2, 29/11/2026): a aba Anúncios refeita e o vínculo manual / estoque virtual na
// linha, com as telas de verdade do ERP (os arquivos na ordem do index.html) num navegador de mentira
// (jsdom). Nada sai daqui: o fetch dublê responde no formato do contrato da leva
// (relatorios/mudancas_29nov/contrato_M161_M164.md §3, §5, §6 e §7) e guarda o que a tela pediu.
//   node erp_local_tests/anuncios.cjs
const {test,afterEach}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {createRequire}=require('node:module');
const {randomUUID}=require('node:crypto');
const webRequire=createRequire(path.resolve(__dirname,'../../web/package.json'));
const {JSDOM}=webRequire('jsdom');
const assets=path.resolve(__dirname,'../app/erp_local/static');
const html=fs.readFileSync(path.join(assets,'index.html'),'utf8');
const scripts=[...html.matchAll(/<script src="\/assets\/([^"]+)"/g)].map(m=>m[1]);
const code=scripts.map(name=>fs.readFileSync(path.join(assets,name),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=6)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
async function until(cond,what,ms=3000){const t=Date.now();while(!cond()){if(Date.now()-t>ms)throw new Error('esperou demais: '+what);await wait(5);}}

// As contas e as 10 plataformas (A–Z pelo nome); a kfa não vem em /contas (outra equipe).
// M-774/M-775 (Prévia 144): o cadastro Plataforma (M-756) como o ERP o entrega (state.plataformas_cadastro, na ordem
// do cadastro) e as 11 plataformas A–Z pelo Nome (as colunas da Produto x Anúncio e o filtro da Anúncios): ML, não
// "ML"; a Site entra.
const CADASTRO=[['ml','ML'],['shopee','Shopee'],['amazon','Amazon'],['aliexpress','AliExpress'],['temu','Temu'],['tiktok','TikTok'],['shein','Shein'],['magalu','Magalu'],['carrefour','Carrefour'],['netshoes','Netshoes'],['site','Site']].map(([codigo,nome],i)=>({codigo,nome,ordem:i+1,simbolo:''}));
const PLATS=CADASTRO.map(p=>[p.codigo,p.nome]).sort((a,b)=>a[1].localeCompare(b[1],'pt-BR'));
const CONTAS=[
 {integration_id:'i-am-kfa',conta:'kfa',plataforma:'amazon',plataforma_nome:'Amazon',equipe:null},
 {integration_id:'i-mg-vr',conta:'VR',plataforma:'magalu',plataforma_nome:'Magalu',equipe:'3'},
 {integration_id:'i-ml-atlas',conta:'atlas',plataforma:'ml',plataforma_nome:'ML',equipe:'1'},
 {integration_id:'i-sh-atlas',conta:'Atlas',plataforma:'shopee',plataforma_nome:'Shopee',equipe:'1'},
 {integration_id:'i-sh-barbosa',conta:'barbosa',plataforma:'shopee',plataforma_nome:'Shopee',equipe:'2'},
];
function linha(id,o){
 const c=CONTAS.find(x=>x.integration_id===id),external=o.external_id??o.anuncio,variation=o.chave_var!==undefined?o.chave_var:(o.variacao||null);
 const linked=!!o.produto_sku&&o.situacao!=='Sem vínculo';
 return {chave_id:`${id}|${c.plataforma}|${external}|${variation??''}`,chave:{integration_id:id,external_id:external,variation_id:variation},
  plataforma:c.plataforma,plataforma_nome:c.plataforma_nome,integration_id:id,conta:c.conta,equipe:c.equipe,
  anuncio:o.anuncio,variacao:o.variacao||'',nome_anuncio:o.nome_anuncio||'',sku_anuncio:o.sku_anuncio||'',
  produto_id:o.produto_id??null,produto_sku:o.produto_sku??null,produto_nome:o.produto_nome??null,produto_situacao:o.produto_situacao??(o.produto_sku?'A':null),
  estoque_anuncio:o.estoque_anuncio??null,estoque_fonte:o.estoque_fonte||(o.link_id?'enviado':'lido'),last_sync_status:o.last_sync_status??null,last_sync_at:o.last_sync_at??null,
  estoque_produto:o.estoque_produto??null,situacao:o.situacao||(linked?'Vinculado':'Sem vínculo'),link_id:o.link_id??null,origem:o.origem??(o.link_id?'automatico':null),antes_sku:o.antes_sku??null,
  sku_diferente:!!o.sku_diferente,virtual_ligado:!!o.virtual_ligado,virtual:o.virtual??null,desfeito_a_mao:!!o.desfeito_a_mao,variacoes_nao_lidas:!!o.variacoes_nao_lidas,status_loja:'active',motivo:o.motivo??null,
  // M-709: os campos novos do servidor (a conta sem Flex: null nos quatro).
  sem_registro_estoque:!!o.sem_registro_estoque,armazem_flex:o.armazem_flex??null,estoque_flex:o.estoque_flex??null,flex:o.flex??null,flex_loja:o.flex_loja??null};
}
// Os exemplos do pedido (Magalu VR, Shopee barbosa, ML atlas, Amazon kfa) e um de cada marca.
// Situação de 30/11, como ficou na M-812 (12/12): um "Anúncio desativado" (código genérico, "xx" e um número, era
// "Avulso"; pausado na loja), dois "Produto não encontrado" (o produto excluído e o código de nenhum produto ativo:
// eram "Nada a vincular" com motivo) e um "Nada a vincular" (encerrado na loja, com o motivo).
function situacaoRows(){
 return [
  linha('i-sh-barbosa',{anuncio:'9001',variacao:'1',nome_anuncio:'Capa código genérico',sku_anuncio:'xx1',situacao:'Anúncio desativado',estoque_anuncio:5}),
  linha('i-ml-atlas',{anuncio:'MLB8001',nome_anuncio:'Encerrado no ML',sku_anuncio:'dg088.ci',situacao:'Nada a vincular',motivo:'Anúncio encerrado na loja',estoque_anuncio:0}),
  linha('i-am-kfa',{anuncio:'B0EXCLUIDO',external_id:'velho.sp',chave_var:'B0EXCLUIDO',nome_anuncio:'Produto excluído',sku_anuncio:'velho.sp',antes_sku:'velho.sp',produto_id:'p-velho',produto_sku:'velho.sp',produto_nome:'Velho',produto_situacao:'E',situacao:'Produto não encontrado',estoque_anuncio:0,last_sync_status:'ok',last_sync_at:'2026-11-29T09:00:00Z',link_id:'L8'}),
  linha('i-sh-atlas',{anuncio:'9002',variacao:'7',nome_anuncio:'Sem código no catálogo',sku_anuncio:'nada.ci',situacao:'Produto não encontrado',estoque_anuncio:3}),
 ];
}
// M-812: as chaves do filtro de Situação, e as que ficam fora da lista sem ele.
const SITUACAO_CHAVE={Vinculado:'vinculado','Sem vínculo':'sem_vinculo','Anúncio desativado':'anuncio_desativado','Produto não encontrado':'produto_nao_encontrado','Nada a vincular':'nada_a_vincular'};
const FORA_CHAVE={'Produto não encontrado':'produto_nao_encontrado','Nada a vincular':'nada_a_vincular'};
function baseRows(filler=0){
 const rows=[
  linha('i-ml-atlas',{anuncio:'MLB5556040565',nome_anuncio:'Kit DG088 com A001',sku_anuncio:'dg088.ci+a001.ci',produto_id:'p-kit',produto_sku:'dg088.ci+a001.ci',produto_nome:'Kit DG088 + A001',estoque_anuncio:1216,last_sync_status:'skipped',last_sync_at:'2026-11-29T10:30:00Z',estoque_produto:472,link_id:'L1'}),
  linha('i-sh-barbosa',{anuncio:'22499563693',variacao:'219623382064',nome_anuncio:'DG088 Celular',sku_anuncio:'dg088.ci',produto_id:'p-dg088',produto_sku:'dg088.ci',produto_nome:'Celular DG088',estoque_anuncio:1222,last_sync_status:'ok',last_sync_at:'2026-11-29T12:45:00Z',estoque_produto:1182,link_id:'L2'}),
  linha('i-mg-vr',{anuncio:'dg088-ci-a001-ci',nome_anuncio:'Kit Magalu',sku_anuncio:'dg088.ci.a001.ci'}),
  linha('i-am-kfa',{anuncio:'B0FW5VDY42',external_id:'a015',chave_var:'B0FW5VDY42',nome_anuncio:'Fone A015',sku_anuncio:'a015',produto_id:'p-a015',produto_sku:'a015',produto_nome:'Fone A015',estoque_anuncio:1641,last_sync_status:'ok',last_sync_at:'2026-11-29T12:00:00Z',estoque_produto:1641,link_id:'L4',origem:'manual'}),
  linha('i-sh-atlas',{anuncio:'111',variacao:'222',nome_anuncio:'Capa X1',sku_anuncio:'x1.sp',produto_id:'p-x1',produto_sku:'x1.ci',produto_nome:'Capa X1',estoque_anuncio:1,last_sync_status:'retryable',last_sync_at:'2026-11-29T11:00:00Z',estoque_produto:-2,link_id:'L5',sku_diferente:true,virtual_ligado:true,virtual:1}),
  linha('i-sh-atlas',{anuncio:'333',nome_anuncio:'Película sem variações lidas',sku_anuncio:'pel.sp',variacoes_nao_lidas:true,estoque_anuncio:4}),
  linha('i-ml-atlas',{anuncio:'MLB777',nome_anuncio:'Antigo excluído',sku_anuncio:'old.sku',antes_sku:'old.sku',produto_id:'p-old',produto_sku:'old.sku',produto_nome:'Velho',produto_situacao:'E',situacao:'Sem vínculo',estoque_anuncio:0,last_sync_status:'requires_review',last_sync_at:'2026-11-29T09:00:00Z',link_id:'L7'}),
 ];
 for(let i=0;i<filler;i++)rows.push(linha('i-ml-atlas',{anuncio:`MLB9${String(i).padStart(3,'0')}`,nome_anuncio:`Z filler ${String(i).padStart(3,'0')}`,sku_anuncio:`f${i}`}));
 return rows;
}
// M-274: anúncios com códigos compridos (90 letras), para o teto de 4.000 letras do filtro por código.
function longRows(n){return Array.from({length:n},(_,i)=>linha('i-ml-atlas',{anuncio:`MLBL${String(i).padStart(3,'0')}`,nome_anuncio:`Longo ${i}`,sku_anuncio:`l${String(i).padStart(3,'0')}-`+'x'.repeat(86)}));}
// O código de uma linha na coluna (M-269): anúncio = sku_anuncio; produto = só no "Vinculado"; "" = em branco.
const codeOf=(r,col)=>col==='anuncio'?String(r.sku_anuncio||'').trim().toLowerCase():r.situacao==='Vinculado'?String(r.produto_numero??r.produto_sku??'').trim().toLowerCase():'';
// M-359: o código sem a tag de envio de cada peça, como o servidor (erp_local/numero.py).
const numeroDe=(sku,tags)=>String(sku||'').toLowerCase().split('+').map(x=>{const peca=x.trim(),t=tags.filter(t=>peca.length>t.length&&peca.endsWith(t)).sort((a,b)=>b.length-a.length)[0];return t?peca.slice(0,-t.length):peca;}).join('+');
// O catálogo ativo do menu Vincular: o kit da sugestão, o celular e 120 outros "dg…".
const CATALOGO=[{id:'p-kit',sku:'dg088.ci+a001.ci',nome:'Kit DG088 + A001'},{id:'p-dg088',sku:'dg088.ci',nome:'Celular DG088'},
 ...Array.from({length:120},(_,i)=>({id:`p-${i}`,sku:`dg${String(200+i)}.ci`,nome:`Celular ${200+i}`}))];
const plain=v=>JSON.parse(JSON.stringify(v));
const TAGS_DO_SERVIDOR=['.sp','.cd','.ra','.ci','.pi','.dv'];
// tags (M-359): o que Cadastros › Tag de envio responde (null = sem resposta); antigo: o ERP que ainda não conhece por_numero;
// excluidosNaCopia: códigos excluídos só na cópia do DaVinci (inativos no ERP), que o servidor deixa fora da soma dele.
function fake({filler=0,situacoes=false,longos=0,tags=null,antigo=false,rows=null,products=null,excluidosNaCopia=[],flexAcesso=false}={}){
 const f={calls:[],tags,antigo,flexAcesso,holdTags:null,rows:rows||[...baseRows(filler),...(situacoes?situacaoRows():[]),...longRows(longos)],holdCodigos:null,holdExato:null,codigosFalha:null,motivos:{},captured:'2026-11-29T10:00:00Z',aviso:null,jobs:[],refs:[],virt:{},onPoll:null,
  contasResp:{contas:CONTAS.filter(c=>c.integration_id!=='i-am-kfa').map(c=>({...c,rotulo:`${c.conta} · ${c.plataforma_nome}`,leitor:'vincular',tem_leitor:true})),total:4,com_leitor:4,pode_atualizar:true,em_andamento:null},
  atualizarResp:null,vincularResp:null,desfazerResp:null,umResp:null,aoAbrirResp:null,jobsAoAbrir:[],
  // M-813: a lixeira dos anúncios — f.lixRecusa (chave → motivo), f.lixDetalhe (chave → "vinculado"), o que está lá e o que
  // a próxima releitura da cópia tira ou devolve.
  lixRecusa:{},lixDetalhe:{},lixeira:[],lixPendente:[],lixVolta:[],lixFalha:null};
 f.key=anuncio=>f.rows.find(r=>r.anuncio===anuncio).chave_id;
 f.state={products:[
  {sku:'dg088.ci+a001.ci',name:'Kit DG088 + A001',kind:'simple',components:[],balances:[{depot:'geral',physical:'512',reserved:'0',available:'512'}]},
  {sku:'dg088.ci',name:'Celular DG088',kind:'simple',components:[],balances:[{depot:'geral',physical:'1182',reserved:'0',available:'1182'}]},
  {sku:'a015',name:'Fone A015',kind:'simple',components:[],balances:[{depot:'geral',physical:'9',reserved:'0',available:'9'}]},
 ],deposits:[{id:'geral',name:'Geral'}],orders:[],purchases:[],movements:[],events:[],accounts:[],plataformas_cadastro:CADASTRO};
 if(products)f.state.products=products;
 // M-359: as linhas como o ERP as devolve (listings._number_view): com por_numero e as tags, o número, a soma e a marca.
 f.porNumero=p=>{
  const tags=String(p.get('tags_envio')||'').split(',').filter(Boolean);if(f.antigo||p.get('por_numero')!=='1'||!tags.length)return f.rows.slice();
  const soma=f.soma(tags);
  return f.rows.map(r=>{const n=r.produto_sku?numeroDe(r.produto_sku,tags):'';return {...r,produto_numero:n,estoque_produto:n&&r.situacao==='Vinculado'?soma[n]??null:null,sku_diferente:r.sku_diferente&&numeroDe(r.sku_anuncio,tags)!==n};});
 };
 // A soma do servidor no dublê: a do número (com as tags) ou a do código (sem elas), fora os excluídos.
 f.soma=tags=>{const soma={};for(const x of f.state.products){if(x.details?.status==='deleted'||excluidosNaCopia.includes(x.sku))continue;const n=numeroDe(x.sku,tags),v=x.balances[0].available;soma[n]=v===null||soma[n]===null?null:(soma[n]||0)+Number(v);}return soma;};
 // M-710: GET /api/erp-local/anuncios/venda — os números da linha vinculada (ou desfeita) agora na tela, pelo mesmo
 // modelo da soma, com as tags que o servidor conhece (ele lê Cadastros sozinho: TAGS_DO_SERVIDOR) e, na conta com
 // Flex (f.flex: integration_id → armazém), o Disponível do código do número nesse armazém (sem vínculo: 0).
 f.flex={};
 f.venda=p=>{
  const sku=String(p.get('produto_sku')||'').trim().toLowerCase(),where=f.flex[p.get('integration_id')]??null,tags=TAGS_DO_SERVIDOR,n=sku?numeroDe(sku,tags):'';
  const no=sku&&where?f.state.products.find(x=>x.sku.toLowerCase()===`${n}${where}`):null,flex=where?(no?Number(no.balances[0].available):0):null;
  return {estoque_produto:sku?f.soma(tags)[n]??null:null,sem_registro_estoque:!!sku&&!f.state.products.some(x=>x.sku.toLowerCase()===sku),armazem_flex:where,estoque_flex:flex,flex:flex===null?null:flex>=1?'Ativado':'Desativado'};
 };
 f.list=p=>{
  const lista=k=>p.has(k)?p.get(k).split(','):null,low=v=>String(v??'').toLowerCase(),faixa=n=>n===null||n===undefined?'zerado':n<0?'negativo':n>0?'positivo':'zerado';
  let rows=f.porNumero(p);const q=low(p.get('q'));
  if(q)rows=rows.filter(r=>[r.sku_anuncio,r.produto_sku,r.nome_anuncio,r.produto_nome,r.anuncio,r.variacao].some(v=>low(v).includes(q)));
  const pl=lista('plataforma'),co=lista('conta')?.map(low),eq=lista('equipe'),si=lista('situacao'),ea=lista('estoque_anuncio'),vi=lista('virtual'),ep=lista('estoque_produto');
  if(pl)rows=rows.filter(r=>pl.includes(r.plataforma));
  if(co)rows=rows.filter(r=>co.includes(low(r.conta)));
  if(eq)rows=rows.filter(r=>eq.includes(r.equipe));
  if(si)rows=rows.filter(r=>si.includes(SITUACAO_CHAVE[r.situacao]));
  if(ea)rows=rows.filter(r=>ea.includes(faixa(r.estoque_anuncio)));
  if(vi)rows=rows.filter(r=>vi.includes(r.virtual_ligado?'com':'sem'));
  if(ep)rows=rows.filter(r=>ep.includes(faixa(r.estoque_produto)));
  // M-709: Flex e Estoque Flex (a conta sem Flex = sem_flex).
  const fl=lista('flex'),ef=lista('estoque_flex');
  if(fl)rows=rows.filter(r=>fl.includes(r.armazem_flex===null?'sem_flex':r.flex==='Ativado'?'ativado':'desativado'));
  if(ef)rows=rows.filter(r=>ef.includes(r.armazem_flex===null?'sem_flex':(r.estoque_flex??0)>=1?'com_estoque':'zerado'));
  // M-269/M-274: Código do anúncio / Código do produto, antes do fora_da_lista.
  for(const col of ['anuncio','produto']){
   const modo=p.get(`codigo_${col}_modo`);if(!modo)continue;
   assert.ok(['so','menos'].includes(modo),'modo: '+modo);
   const set=new Set(String(p.get(`codigo_${col}`)||'').split('\n').map(x=>x.trim().toLowerCase()).filter(Boolean).map(x=>x==='__branco__'?'':x));
   rows=rows.filter(r=>set.has(codeOf(r,col))===(modo==='so'));
  }
  // Sem o filtro de Situação, os "Produto não encontrado" e os "Nada a vincular" ficam fora e são contados (com os
  // outros filtros), cada um na sua chave. As chaves de antes (sem_produto, avulso) não estão aqui de propósito: a
  // tela só manda as novas.
  const foraPor={produto_nao_encontrado:0,nada_a_vincular:0};
  if(!si)for(const row of rows)if(row.situacao in FORA_CHAVE)foraPor[FORA_CHAVE[row.situacao]]++;
  const fora=foraPor.produto_nao_encontrado+foraPor.nada_a_vincular;
  if(!si)rows=rows.filter(r=>!(r.situacao in FORA_CHAVE));
  const cmp=(a,b)=>String(a).localeCompare(String(b),'pt-BR');
  rows.sort((a,b)=>cmp(a.plataforma_nome,b.plataforma_nome)||cmp(a.conta,b.conta)||cmp(a.nome_anuncio,b.nome_anuncio)||cmp(a.anuncio,b.anuncio)||cmp(a.variacao,b.variacao)||cmp(a.chave_id,b.chave_id));
  const todas=p.get('todas')==='1',offset=Number(p.get('offset')||0),limit=Number(p.get('limit')||100);
  const vis=CONTAS.filter(c=>(!pl||pl.includes(c.plataforma))&&(!co||co.includes(low(c.conta)))&&(!eq||eq.includes(c.equipe)));
  const nomes=[...new Map([...CONTAS].reverse().map(c=>[low(c.conta),c.conta])).values()].sort(cmp);
  return plain({rows:todas?rows:rows.slice(offset,offset+limit),total:rows.length,fora_da_lista:fora,fora_por_situacao:foraPor,offset:todas?0:offset,limit,
   plataformas:PLATS.map(([id,nome])=>({id,nome,contas:CONTAS.filter(c=>c.plataforma===id).length})),
   contas:nomes.map(nome=>({nome,integration_ids:CONTAS.filter(c=>low(c.conta)===low(nome)).map(c=>c.integration_id),plataformas:CONTAS.filter(c=>low(c.conta)===low(nome)).map(c=>c.plataforma)})),
   equipes:f.equipes?f.equipes.map(x=>x.id):['1','2','3'],equipes_cadastro:f.equipes,contas_visiveis:vis,copia:{captured_at:f.captured,links_total:7,links_copiados:7,variacoes_total:0,variacoes_copiadas:0,aviso:f.aviso}});
 };
 f.produtos=p=>{
  const row=f.rows.find(r=>r.chave_id===p.get('chave_id'));
  const sugestao=row?.sku_anuncio==='dg088.ci.a001.ci'?CATALOGO[0]:null;
  const busca=sugestao?sugestao.sku:row?.situacao==='Vinculado'?row.produto_sku:String(row?.sku_anuncio||'').split(/[.\-+ ]/)[0];
  // M-269: exato=1 — no máximo o produto ativo de código igual; senão o motivo (f.motivos: código → motivo).
  if(p.get('exato')==='1'){
   const q=String(p.get('q')||'').trim().toLowerCase(),item=q?CATALOGO.find(i=>i.sku.toLowerCase()===q):null;
   return plain({itens:item?[item]:[],mostrando:item?1:0,total:item?1:0,sugestao,busca_inicial:busca,motivo:!q||item?null:f.motivos[q]||'nao_cadastrado'});
  }
  const q=String(p.get('q')||'').toLowerCase(),hits=CATALOGO.filter(i=>!q||i.sku.toLowerCase().includes(q)||i.nome.toLowerCase().includes(q)).sort((a,b)=>a.sku.localeCompare(b.sku));
  return plain({itens:hits.slice(0,50),mostrando:Math.min(50,hits.length),total:hits.length,sugestao,busca_inicial:busca});
 };
 // M-269: GET /anuncios/codigos — os códigos da coluna (uma vez cada, números em ordem), até 50, com a busca.
 f.codigos=p=>{
  const col=p.get('coluna'),q=String(p.get('q')||'').trim().toLowerCase(),limite=Number(p.get('limite')||50);
  const spelled=new Map();let blank=0;
  for(const r of f.porNumero(p)){const c=codeOf(r,col);if(!c){blank++;continue;}if(!spelled.has(c))spelled.set(c,String(col==='anuncio'?r.sku_anuncio:r.produto_numero??r.produto_sku).trim());}
  const all=[...spelled].sort((a,b)=>a[1].localeCompare(b[1],'pt-BR',{numeric:true})).filter(([c])=>c.includes(q)).map(([,x])=>x);
  return plain({itens:all.slice(0,limite),total:all.length,em_branco:blank});
 };
 f.handle=async(url,options={})=>{
  const u=new URL(url,'http://127.0.0.1:8765'),method=String(options.method||'GET').toUpperCase(),body=options.body?JSON.parse(options.body):null;
  f.calls.push({path:u.pathname,params:Object.fromEntries(u.searchParams),method,body,headers:options.headers||{},credentials:options.credentials});
  const reply=(status,data)=>({ok:status<400,status,json:async()=>plain(data)});
  if(u.pathname==='/api/erp-local/state')return reply(200,f.state);
  if(u.pathname==='/api/produto-cadastros/listas'){const tags=f.tags,hold=f.holdTags;if(hold)await hold;return tags?reply(200,{categorias:['Celular'],tags_envio:tags}):reply(503,{});}
  if(/^\/api\/(produto-regras|produto-cadastros|produto-midias)\//.test(u.pathname))return reply(503,{});
  if(u.pathname==='/api/erp-local/anuncios')return reply(200,f.list(u.searchParams));
  if(u.pathname==='/api/erp-local/anuncios/venda')return f.vendaFalha?reply(503,{}):reply(200,f.venda(u.searchParams));
  // M-710: quem vê o Flex (f.flexAcesso); sem ele, 404 (como hoje nos outros testes: sem as duas colunas).
  if(u.pathname==='/api/flex/acesso')return f.flexAcesso?reply(200,{ok:true,cidade:'São Bernardo do Campo',lote:'sp',pode_agir:true}):reply(404,{});
  // M-1113: o botão Flex (GET /api/flex/tags: f.flexTags, sem ele 404 como para quem não vê o Flex; PUT …/<tag>:
  // f.flexPut(id, corpo) → [status, resposta]).
  if(u.pathname==='/api/flex/tags'&&method==='GET'){if(f.holdFlexTags)await f.holdFlexTags;return f.flexTags?reply(200,f.flexTags):reply(404,{detail:'Not Found'});}
  const tagFlex=u.pathname.match(/^\/api\/flex\/tags\/([^/]+)$/);
  if(tagFlex&&method==='PUT'){const [st,resp]=f.flexPut?f.flexPut(decodeURIComponent(tagFlex[1]),body):[404,{detail:'Not Found'}];if(st<400)f.flexTags=resp;return reply(st,resp);}
  if(u.pathname==='/api/erp-local/anuncios/codigos'){
   const hold=f.holdCodigos;f.holdCodigos=null;const resp=f.codigosFalha?[500,{message:f.codigosFalha}]:[200,f.codigos(u.searchParams)];
   if(hold)await hold;return reply(...resp);
  }
  if(u.pathname==='/api/erp-local/anuncios/produtos'){
   const exato=u.searchParams.get('exato')==='1',hold=exato?f.holdExato:null;if(exato)f.holdExato=null;
   const resp=exato&&f.exatoFalha?[503,{message:f.exatoFalha}]:[200,f.produtos(u.searchParams)];
   if(hold)await hold;return reply(...resp);
  }
  if(u.pathname==='/api/erp-local/anuncios/releitura'&&method==='POST'){
   if(f.lixPendente.length||f.lixVolta.length){f.rows=f.rows.filter(r=>!f.lixPendente.includes(r.chave_id)).concat(f.lixVolta);f.lixPendente=[];f.lixVolta=[];}
   return reply(202,{pedido_id:1,pedido_em:'2026-11-29T13:00:30Z',captured_at:f.captured});
  }
  if(u.pathname==='/api/erp-local/reference'){f.onPoll?.('reference');return reply(200,{configured:true,snapshot:{captured_at:f.refs.length>1?f.refs.shift():f.refs[0]||f.captured}});}
  if(u.pathname==='/api/anuncios/atualizar-contas/contas')return reply(200,f.contasResp);
  if(u.pathname==='/api/anuncios/atualizar-contas'&&method==='POST')return f.atualizarResp?reply(...f.atualizarResp):reply(201,{job_id:'J1',contas:body.integration_ids.length,com_leitor:body.integration_ids.length,ignoradas:0});
  if(u.pathname==='/api/jobs/J1'){f.onPoll?.('job');return reply(200,f.jobs.length>1?f.jobs.shift():f.jobs[0]);}
  // M-815 "Um anúncio" e M-814 "ao abrir a aba" (sem resposta marcada: a chave desligada).
  if(u.pathname==='/api/anuncios/atualizar-um'&&method==='POST')return f.umResp?reply(...(typeof f.umResp==='function'?f.umResp(body):f.umResp)):reply(200,{numero:body.numero,plataforma:'ml',contas_procuradas:2,encontrado:false,lidos:0,vinculados:0,criados_sem_tag:0,ja_vinculados:0,sem_vinculo:0,contas:[],erros:[],message:'Anúncio não encontrado em nenhuma conta.',lido_em:null});
  if(u.pathname==='/api/anuncios/vincular-ao-abrir'&&method==='POST')return reply(...(f.aoAbrirResp||[200,{iniciado:false,motivo:'desligado',job_id:null}]));
  if(u.pathname==='/api/jobs/J-ABRIR'){f.onPoll?.('job-abrir');return reply(200,f.jobsAoAbrir.length>1?f.jobsAoAbrir.shift():f.jobsAoAbrir[0]);}
  if(u.pathname==='/api/vinculos/manual'&&method==='POST'){
   if(f.vincularResp)return reply(...f.vincularResp);
   const item=CATALOGO.find(i=>i.id===body.product_id);
   return reply(200,{acao:'criado',vinculo:{id:'L9',product_id:item.id,integration_id:body.integration_id,external_id:body.external_id,variation_id:body.variation_id,stock:512,last_sync_status:'ok',last_sync_at:'2026-11-29T13:00:00Z',origem:'manual',produto_sku:item.sku,produto_nome:item.nome,produto_situacao:'A',situacao:'Vinculado',external_sku:item.sku,estoque_virtual_ligado:false,estoque_virtual:null,updated_at:'2026-11-29T13:00:00Z'},envio:{status:'ok',enviado:512},aviso:'A Magalu ainda não publicou este anúncio (BLOCKED): o estoque vai assim mesmo.',avisos:[]});
  }
  if(u.pathname==='/api/vinculos/manual/desfazer'&&method==='POST')return reply(200,f.desfazerResp||{acao:'desfeito_a_mao',vinculo:null,situacao:'Sem vínculo',desfeito_a_mao:true,envio:null,estoque_no_anuncio:1222,aviso:null,avisos:['O Flex para de mandar esta variação.']});
  // M-813: o contrato da M-550 (so_conferir dá o detalhe ou a recusa de cada um; depois, excluidos/recusados/notas).
  if(u.pathname==='/api/anuncios-lixeira/excluir-varios'&&method==='POST'){
   if(f.lixFalha)return reply(503,{detail:{message:f.lixFalha}});
   const ids=body.ids.map(String),nome=id=>{const x=f.rows.find(y=>y.chave_id===id);return x?[x.anuncio,x.variacao].filter(Boolean).join(' · '):id;};
   const recusados=ids.filter(id=>id in f.lixRecusa).map(id=>({id,nome:nome(id),motivo:f.lixRecusa[id]})),ok=ids.filter(id=>!(id in f.lixRecusa));
   if(body.so_conferir)return reply(200,{detalhes:Object.fromEntries(ok.map(id=>[id,f.lixDetalhe[id]||'sem vínculo'])),recusados});
   for(const id of ok){const x=f.rows.find(y=>y.chave_id===id);if(x)f.lixeira.unshift({id:`LX-${x.anuncio}`,chave_id:id,integration_id:x.integration_id,plataforma:x.plataforma,conta:x.conta,anuncio:x.anuncio,variacao:x.variacao||'',sku:x.sku_anuncio,titulo:x.nome_anuncio,excluido_em:'2026-12-13T05:00:00Z',excluido_por:'Eduardo',linha:x});}
   f.lixPendente.push(...ok);
   return reply(200,{excluidos:ok,recusados,notas:[]});
  }
  if(u.pathname==='/api/anuncios-lixeira'&&method==='GET')return reply(200,{itens:f.lixeira.map(({linha,...x})=>x),total:f.lixeira.length});
  if(u.pathname==='/api/anuncios-lixeira/restaurar-varios'&&method==='POST'){
   const ids=body.ids.map(String),volta=f.lixeira.filter(x=>ids.includes(x.id));
   f.lixeira=f.lixeira.filter(x=>!ids.includes(x.id));f.lixVolta.push(...volta.map(x=>x.linha));
   return reply(200,{restaurados:volta.map(x=>x.id),recusados:[],notas:[]});
  }
  const virtual=u.pathname.match(/^\/api\/product-links\/([^/]+)\/estoque-virtual$/);
  if(virtual){
   const id=virtual[1],v=f.virt[id]||{ligado:false,numero:null};
   if(method==='GET')return reply(200,{vinculo:{id},ligado:v.ligado,numero:v.numero,sem_virtual:1222,com_virtual:v.ligado?Math.min(1222,v.numero):1222,envio:null,aviso:null,avisos:[]});
   if(typeof body.numero!=='number'&&body.numero!==null)return reply(422,{detail:{code:'estoque_virtual_invalido',message:'é um número inteiro de peças'}});
   f.virt[id]={ligado:body.ligado,numero:body.numero??v.numero};
   const com=body.ligado?Math.min(1222,body.numero):1222;
   return reply(200,{vinculo:{id,stock:com,last_sync_status:'ok',last_sync_at:'2026-11-29T13:05:00Z',estoque_virtual_ligado:body.ligado,estoque_virtual:f.virt[id].numero,estoque_virtual_em:'2026-11-29T13:05:00Z'},ligado:body.ligado,numero:f.virt[id].numero,sem_virtual:1222,com_virtual:com,envio:{status:'ok',enviado:com},aviso:null,avisos:[]});
  }
  return reply(404,{});
 };
 return f;
}
const setup=(opts={})=>setupCom(fake(opts));
// prazo (M-359): encurta a espera pelas tags (3 s na tela). codigo (M-1113): as telas com alguma troca (o tempo da
// releitura da janela Flex). url (M-1114): o endereço em que o ERP abre (o ?aba=anuncios do link antigo).
async function setupCom(f,{prazo=0,codigo=code,url='http://127.0.0.1:8765/'}={}){
 const dom=new JSDOM(html,{url,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 if(prazo){const st=w.setTimeout.bind(w);w.setTimeout=(fn,ms,...a)=>st(fn,ms===3000?prazo:ms,...a);}
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};
 w.fetch=(url,options)=>f.handle(url,options);
 // Um eval só: o const/let do alto dos arquivos não é visto de um segundo eval. A ponte (só do teste)
 // encurta os prazos do Atualizar e manda reler a lista.
 w.eval(codigo+'\n;window.__anuTeste={description:anuProdutoNome,excelValue:anuExcelValue,tempos:atualizarTempos,reler(){anuKey=null;anuRender();},aoVivo:itens=>stockChangesApply(itens),estado:()=>refresh(),marcar:ids=>{anuMarcar(ids,true);anuRender();}};');
 await settle();
 d.querySelector('nav [data-page=products]').click();
 const e={dom,w,d,f};
 e.listings=async()=>{d.querySelector('[data-products-view=listings]').click();await settle();};
 // M-813: a 1ª coluna (32px, cabeçalho vazio) é a da caixinha: fora dos cabeçalhos, mas conta na posição da célula.
 e.headers=()=>[...d.querySelectorAll('table.lst-grid thead th:not(.lst-check)')].map(th=>th.textContent);
 e.row=anuncio=>d.querySelector(`tr[data-lst-row="${f.key(anuncio)}"]`);
 e.cell=(anuncio,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return e.row(anuncio).children[i+1];};
 e.text=(anuncio,label)=>e.cell(anuncio,label).textContent;
 // A Situação de uma linha: o valor e, no "Nada a vincular", o motivo escrito embaixo (null sem ele).
 e.situacao=anuncio=>{const td=e.cell(anuncio,'Situação');return [td.firstChild.textContent,td.querySelector('[data-lst-motivo]')?.textContent??null];};
 e.anuncios=()=>[...d.querySelectorAll('table.lst-grid tbody tr[data-lst-row]')].map(tr=>f.rows.find(r=>r.chave_id===tr.dataset.lstRow).anuncio);
 e.lists=()=>f.calls.filter(c=>c.path==='/api/erp-local/anuncios');
 e.last=()=>e.lists().at(-1).params;
 e.posts=path=>f.calls.filter(c=>c.method==='POST'&&c.path===path);
 // Digitar = o campo com o foco, o texto e o evento input (como o navegador).
 e.type=(el,value)=>{el.focus();el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));};
 e.key=(el,key)=>el.dispatchEvent(new w.KeyboardEvent('keydown',{key,bubbles:true}));
 e.change=(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));};
 e.option=(key,value)=>d.querySelector(`[data-lst-option="${key}"][value="${value}"]`);
 e.notice=()=>d.getElementById('notice').textContent;
 e.menuLabels=()=>[...d.querySelectorAll('[data-lst-menu-box] .catalog-bar-options label')].map(l=>l.textContent);
 return e;
}

test('M-162: tabs in A–Z open on Produtos; Produto x Anúncio has its own tab; the Anúncios bar; the Produtos tab stays the same',async()=>{
 const e=await setup(),d=e.d;
 // M-256 (02/12/2026): "Movimentação" depois de "Produtos" (fora do A–Z, como o pedido manda; movimentacao.cjs).
 assert.deepEqual([...d.querySelectorAll('#products-view-tabs [data-products-view]')].map(t=>t.textContent),['Anúncios','Conferência','Movimentação','Produto x Anúncio','Produtos']);
 assert.equal(d.querySelector('#products-view-tabs .active').dataset.productsView,'products');
 const productBar=()=>[...d.querySelectorAll('#catalog-search > .catalog-bar-filter > button, #catalog-search > button, #catalog-search > .catalog-bar-end > *')].map(b=>b.getAttribute('aria-label')||b.textContent.trim());
 const before=productBar();
 // M-231 (02/12/2026): Incluir entre Configuração e Selecionar todos. M-629 (07/12/2026): sem o botão Categoria.
 assert.deepEqual(before,['Estoque','Tags','Situação','Layout','Excel','Atualizar','Configuração','Incluir','Selecionar todos','Excluir selecionados','3 produtos · 0 selecionados']);
 assert.equal(e.lists().length,0,'a aba Produtos não pede os anúncios');
 // O "Atualizar" da barra de Produtos continua relendo o state.
 const reads=e.f.calls.filter(c=>c.path==='/api/erp-local/state').length;
 d.querySelector('[data-products-refresh]').click();await settle();
 assert.equal(e.f.calls.filter(c=>c.path==='/api/erp-local/state').length,reads+1);
 d.querySelector('[data-products-view=product_ads]').click();
 assert.ok(d.getElementById('produto-anuncio-bar'),'a aba Produto x Anúncio (M-164, produto_anuncio.cjs) com a barra dela');
 assert.equal(d.body.dataset.productsTab,'product_ads');
 await e.listings();
 assert.equal(d.body.dataset.productsTab,'listings');
 const bar=d.getElementById('anuncios-bar');
 assert.ok(bar.classList.contains('catalog-bar'));
 assert.equal(bar.querySelector('[name=query]').getAttribute('placeholder'),'Buscar por SKU ou descrição...');
 assert.deepEqual([...bar.querySelectorAll(':scope > .catalog-bar-filter > button, :scope > button')].map(b=>b.textContent.trim()),['Plataforma','Contas','Equipes','Layout','Excel','Atualizar']);
 assert.ok(bar.querySelector('[data-atualizar-menu]').classList.contains('catalog-bar-primary'),'Atualizar azul');
 assert.equal(bar.querySelectorAll('[data-atualizar-menu] svg').length,2,'Atualizar com a seta');
 assert.equal(bar.querySelector('[data-lst-count]').textContent,'7 anúncios · 0 selecionados');
 // Saíram título e frase, Situação, Pesquisar, Ver ocultos, Vincular, Sincronizar e Organizar.
 for(const gone of ['#listings-filter','[data-listings-refresh]','[data-listings-link]','[data-listings-organize]','[data-homolog-sync]','#content .panel h2'])assert.equal(d.querySelector(gone),null,gone);
 // De volta a Produtos: a mesma barra de antes.
 d.querySelector('[data-products-view=products]').click();
 assert.deepEqual(productBar(),before);
});

test('M-162: Plataforma (only with an account), Contas (one name, with search) and Equipes filter on the server; menus A–Z with Marcar todas · Limpar',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 assert.deepEqual(e.last(),{estoque_de_venda:'1',offset:'0',limit:'100'});
 d.querySelector('[data-lst-menu=plataforma]').click();
 const box=d.querySelector('[data-lst-menu-box=plataforma]');
 assert.equal(box.getAttribute('role'),'group');
 assert.deepEqual([...box.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 assert.deepEqual(e.menuLabels(),['Amazon','Magalu','ML','Shopee'],'só plataformas com conta, A–Z');
 e.change(e.option('plataforma','amazon'),false);await settle();
 assert.equal(e.last().plataforma,'magalu,ml,shopee');
 assert.equal(d.querySelector('[data-lst-menu=plataforma]').textContent,'Plataforma (3)');
 assert.ok(!e.anuncios().includes('B0FW5VDY42'));
 assert.equal(d.activeElement,e.option('plataforma','amazon'),'o foco fica na caixa');
 // Nada marcado = nenhum anúncio, sem perguntar ao ERP.
 const asked=e.lists().length;
 d.querySelector('[data-lst-none=plataforma]').click();await settle();
 assert.equal(e.lists().length,asked);assert.equal(d.querySelector('[data-lst-count]').textContent,'0 anúncios · 0 selecionados');
 assert.match(d.querySelector('table.lst-grid tbody').textContent,/Nenhum anúncio nesta seleção/);
 d.querySelector('[data-lst-all=plataforma]').click();await settle();
 assert.equal(e.last().plataforma,undefined);
 // Clique fora fecha.
 d.body.click();assert.equal(d.querySelector('[data-lst-menu-box]'),null);
 // Contas: um nome por conta, A–Z, com a busca do menu; Limpar vale para as encontradas.
 d.querySelector('[data-lst-menu=conta]').click();
 assert.deepEqual(e.menuLabels(),['atlas','barbosa','kfa','VR']);
 const search=d.querySelector('[data-lst-contas-q]');
 assert.equal(search.getAttribute('placeholder'),'Buscar conta…');assert.equal(d.activeElement,search);
 e.type(search,'b');
 assert.deepEqual(e.menuLabels(),['barbosa']);assert.equal(d.activeElement.getAttribute('data-lst-contas-q'),'');
 d.querySelector('[data-lst-none=conta]').click();await settle();
 assert.equal(e.last().conta,'atlas,kfa,VR');
 assert.ok(!e.anuncios().includes('22499563693'));
 // Esc fecha e o foco volta ao botão.
 e.key(d.activeElement||d.body,'Escape');
 assert.equal(d.querySelector('[data-lst-menu-box]'),null);assert.equal(d.activeElement,d.querySelector('[data-lst-menu=conta]'));
 d.querySelector('[data-lst-menu=conta]').click();d.querySelector('[data-lst-all=conta]').click();await settle();
 assert.equal(e.last().conta,undefined);
 // Equipes pelo Nome (M-941; a resposta sem o cadastro: a reserva). O valor continua o número.
 d.querySelector('[data-lst-menu=equipe]').click();
 assert.deepEqual(e.menuLabels(),['Equipe 1','Equipe 2','Equipe 3']);
 e.change(e.option('equipe','1'),false);await settle();
 assert.equal(e.last().equipe,'2,3');
 assert.equal(d.querySelector('[data-lst-menu=equipe]').textContent,'Equipes (2)');
 // A busca: SKUs, nomes, anúncio e variação, enquanto digita.
 e.type(d.querySelector('#anuncios-bar [name=query]'),'dg088');
 await wait(300);await settle();
 assert.equal(e.last().q,'dg088');assert.equal(e.last().offset,'0');
 assert.equal(d.activeElement,d.querySelector('#anuncios-bar [name=query]'),'o foco continua na busca');
});

test('M-162: Layout with the 12 columns (9 open), remembered in this browser, and Filtrar on eight of them (M-274: the two codes)',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.listings();
 assert.deepEqual(e.headers(),['Plataforma','Conta','Anúncio','Anúncio variação','Código do anúncio','Código do produto','Estoque anúncio','Estoque produto','Situação']);
 assert.equal(d.querySelector('table.lst-grid').style.minWidth,'1312px');
 d.querySelector('[data-lst-menu=layout]').click();
 const rows=[...d.querySelectorAll('[data-lst-layout-row]')];
 assert.deepEqual(rows.map(r=>r.querySelector('label').textContent),['Plataforma','Conta','Equipe','Anúncio','Anúncio variação','Nome do anúncio','Descrição do produto','Código do anúncio','Código do produto','Estoque anúncio','Estoque produto','Situação']);
 assert.equal(rows.filter(r=>r.querySelector('input').checked).length,9);
 assert.deepEqual(rows.filter(r=>r.querySelector('[data-lst-layout-filter]')).map(r=>r.dataset.lstLayoutRow),['plataforma','conta','equipe','sku_anuncio','sku_produto','estoque_anuncio','estoque_produto','situacao']);
 assert.deepEqual([...d.querySelectorAll('[data-lst-menu-box=layout] > .catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar','Ordem original']);
 e.change(d.querySelector('[data-lst-column=equipe]'),true);
 assert.deepEqual(e.headers().slice(0,3),['Plataforma','Conta','Equipe']);
 assert.equal(d.querySelector('table.lst-grid').style.minWidth,'1384px');
 assert.equal(JSON.parse(w.localStorage.getItem('erp.produtos2.anuncios.colunas')).equipe,true);
 assert.ok(d.querySelector('[data-lst-menu-box=layout]'),'o menu continua aberto');
 // Estoque anúncio: Negativo / Positivo / Zerado e, à parte, Com / Sem virtual.
 d.querySelector('[data-lst-layout-filter=estoque_anuncio]').click();
 const box=d.querySelector('[data-lst-layout-box=estoque_anuncio]');
 assert.deepEqual([...box.querySelectorAll('[data-lst-layout-group]')].map(g=>[...g.querySelectorAll('label')].map(l=>l.textContent)),[['Negativo','Positivo','Zerado'],['Com virtual','Sem virtual']]);
 e.change(e.option('virtual','sem'),false);await settle();
 assert.equal(e.last().virtual,'com');
 assert.deepEqual(e.anuncios(),['111']);
 assert.ok(d.querySelector('[data-lst-menu=layout]').classList.contains('is-filtered'),'Layout acende');
 assert.equal(d.querySelector('[data-lst-layout-filter=estoque_anuncio]').textContent,'Filtro ligado');
 d.querySelector('[data-lst-all=virtual]').click();await settle();
 assert.ok(!d.querySelector('[data-lst-menu=layout]').classList.contains('is-filtered'));
 // Estoque produto e Situação.
 d.querySelector('[data-lst-layout-filter=estoque_produto]').click();
 assert.deepEqual([...d.querySelectorAll('[data-lst-layout-box=estoque_produto] label')].map(l=>l.textContent),['Negativo','Positivo','Zerado']);
 e.change(e.option('estoque_produto','positivo'),false);e.change(e.option('estoque_produto','zerado'),false);await settle();
 assert.equal(e.last().estoque_produto,'negativo');
 d.querySelector('[data-lst-all=estoque_produto]').click();await settle();
 d.querySelector('[data-lst-layout-filter=situacao]').click();
 assert.deepEqual([...d.querySelectorAll('[data-lst-layout-box=situacao] label')].map(l=>l.textContent),['Sem vínculo','Vinculado','Anúncio desativado','Produto não encontrado','Nada a vincular']);
 e.change(e.option('situacao','vinculado'),false);await settle();
 assert.equal(e.last().situacao,'sem_vinculo,anuncio_desativado');
 assert.ok(e.anuncios().every(a=>['dg088-ci-a001-ci','333','MLB777'].includes(a)));
 // Plataforma no Layout = o botão da barra (o mesmo filtro).
 d.querySelector('[data-lst-layout-filter=plataforma]').click();
 e.change(e.option('plataforma','shopee'),false);await settle();
 assert.equal(d.querySelector('[data-lst-menu=plataforma]').textContent,'Plataforma (3)');
 // Limpar as colunas.
 d.querySelector('[data-lst-layout-none]').click();
 assert.match(d.querySelector('table.lst-grid tbody').textContent,/Marque ao menos uma coluna no Layout/);
 d.querySelector('[data-lst-layout-all]').click();
 assert.equal(e.headers().length,12);
 // As larguras do pedido no CSS.
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
 for(const rule of ['.lst-grid .lst-col-plataforma,.lst-grid .lst-col-conta{width:110px}','.lst-grid .lst-col-equipe{width:72px}','.lst-grid .lst-col-anuncio,.lst-grid .lst-col-variacao{width:140px}','.lst-grid .lst-col-nome_anuncio,.lst-grid .lst-col-nome_produto{width:240px}','.lst-grid .lst-col-sku_anuncio,.lst-grid .lst-col-sku_produto{width:200px}','.lst-grid .lst-col-estoque_anuncio,.lst-grid .lst-col-estoque_produto{width:110px}','.lst-grid .lst-col-situacao{width:160px}','.lst-grid>thead>tr>th{background:rgb(243,244,246);text-align:center}'])assert.ok(css.includes(rule),rule);
 // Lembrado neste navegador: outra tela com o mesmo armazenamento abre com a Equipe.
 const saved=w.localStorage.getItem('erp.produtos2.anuncios.colunas');
 const again=await setup();again.w.localStorage.setItem('erp.produtos2.anuncios.colunas',saved);
 await again.listings();
 assert.equal(again.headers().length,12);
});

test('M-162: cells — Situação as plain text, codes in mono, "—" when empty, the Estoque anúncio tip by last_sync_status and the marks',async()=>{
 const e=await setup(),d=e.d;e.f.aviso='A cópia tem mais de 2 horas: os números podem estar atrasados.';await e.listings();
 assert.match(d.querySelector('.lst-aviso').textContent,/mais de 2 horas/);
 // ML atlas: "1.216 · sem envio" (o dono aprovou o último enviado).
 assert.equal(e.text('MLB5556040565','Estoque anúncio'),'1.216 · sem envio');
 assert.equal(e.cell('MLB5556040565','Estoque anúncio').title,'Envio pulado em 29/11 07:30: o anúncio está em revisão, pausado ou inativo na conta.');
 assert.equal(e.text('MLB5556040565','Estoque produto'),'472');
 assert.equal(e.text('MLB5556040565','Situação'),'Vinculado');
 // Shopee barbosa: o enviado, com a dica.
 assert.equal(e.text('22499563693','Estoque anúncio'),'1.222');
 assert.equal(e.cell('22499563693','Estoque anúncio').title,'Enviado em 29/11 09:45.');
 assert.equal(e.text('22499563693','Anúncio variação'),'219623382064');
 // Magalu VR sem vínculo: "Vincular", estoque lido da loja ("—"), Situação "Sem vínculo".
 assert.equal(e.text('dg088-ci-a001-ci','Anúncio variação'),'—');
 const vincular=e.cell('dg088-ci-a001-ci','Código do produto').querySelector('button');
 assert.equal(vincular.textContent,'Vincular');assert.ok(vincular.classList.contains('lst-link'));
 assert.equal(e.text('dg088-ci-a001-ci','Estoque anúncio'),'—');
 assert.equal(e.cell('dg088-ci-a001-ci','Estoque anúncio').title,'Estoque lido da conta.');
 assert.equal(e.cell('dg088-ci-a001-ci','Estoque anúncio').querySelector('button'),null,'sem vínculo: sem o menu do virtual');
 assert.equal(e.text('dg088-ci-a001-ci','Estoque produto'),'—');
 assert.equal(e.text('dg088-ci-a001-ci','Situação'),'Sem vínculo');
 // Amazon kfa: anúncio = ASIN, variação vazia, Código do anúncio = seller-SKU; manual.
 assert.equal(e.text('B0FW5VDY42','Anúncio'),'B0FW5VDY42');assert.equal(e.text('B0FW5VDY42','Anúncio variação'),'—');
 assert.equal(e.text('B0FW5VDY42','Código do anúncio'),'a015');assert.equal(e.text('B0FW5VDY42','Código do produto'),'a015 · manual');
 // Shopee Atlas: SKU diferente, virtual, erro.
 assert.equal(e.text('111','Código do produto'),'x1.ci · SKU diferente');
 assert.equal(e.text('111','Estoque anúncio'),'1 · virtual');
 assert.equal(e.cell('111','Estoque anúncio').title,'Envio com erro em 29/11 08:00; vai tentar de novo.');
 assert.equal(e.text('111','Estoque produto'),'-2');
 assert.equal(e.cell('111','Código do produto').querySelector('.lst-mark').textContent,' · SKU diferente');
 // Shopee com variações não lidas: a marca no lugar do Vincular.
 assert.equal(e.text('333','Código do produto'),'variações não lidas');assert.equal(e.cell('333','Código do produto').querySelector('button'),null);
 // Produto excluído = "Sem vínculo", com o Vincular; a dica do envio esperando revisão.
 assert.equal(e.text('MLB777','Situação'),'Sem vínculo');assert.equal(e.text('MLB777','Código do produto'),'Vincular');
 assert.equal(e.cell('MLB777','Estoque anúncio').title,'Envio esperando revisão em 29/11 06:00.');
 // Letra de máquina nos códigos; nomes à esquerda; Situação sem cor.
 for(const label of ['Anúncio','Anúncio variação','Código do anúncio'])assert.ok(e.cell('22499563693',label).classList.contains('lst-code'),label);
 assert.ok(e.cell('22499563693','Código do produto').classList.contains('lst-code'));
 assert.equal(d.querySelectorAll('table.lst-grid .badge').length,0);
 // Descrição do produto só no "Vinculado"; nome longo com a dica.
 d.querySelector('[data-lst-menu=layout]').click();
 e.change(d.querySelector('[data-lst-column=nome_produto]'),true);e.change(d.querySelector('[data-lst-column=nome_anuncio]'),true);
 assert.equal(e.text('MLB777','Descrição do produto'),'—');assert.equal(e.text('22499563693','Descrição do produto'),'Celular DG088');
 assert.ok(e.cell('333','Nome do anúncio').classList.contains('lst-name'));
 assert.equal(e.cell('333','Nome do anúncio').title,'Película sem variações lidas');
});

test('M-162: order from the server and 100 per page with Anterior / Próxima',async()=>{
 const e=await setup({filler:150}),d=e.d;await e.listings();
 assert.deepEqual(e.anuncios().slice(0,4),['B0FW5VDY42','dg088-ci-a001-ci','MLB777','MLB5556040565'],'Plataforma, Conta, Nome do anúncio');
 assert.equal(d.querySelector('.lst-pager span').textContent,'1–100 de 157');
 assert.ok(d.querySelector('[data-lst-page="-1"]').disabled);
 assert.equal(d.querySelector('[data-lst-count]').textContent,'157 anúncios · 0 selecionados');
 d.querySelector('[data-lst-page="1"]').click();await settle();
 assert.equal(e.last().offset,'100');
 assert.equal(d.querySelector('.lst-pager span').textContent,'101–157 de 157');
 assert.ok(d.querySelector('[data-lst-page="1"]').disabled);
 assert.deepEqual(e.anuncios().slice(-3),['111','333','22499563693'],'Shopee no fim: Atlas, depois barbosa');
 d.querySelector('[data-lst-page="-1"]').click();await settle();
 assert.equal(e.last().offset,'0');
 // Filtro novo volta à primeira página.
 d.querySelector('[data-lst-page="1"]').click();await settle();
 d.querySelector('[data-lst-menu=equipe]').click();e.change(e.option('equipe','3'),false);await settle();
 assert.equal(e.last().offset,'0');
});

test('M-162: Excel downloads the whole filtered list (todas=1) in the Layout columns',async()=>{
 const e=await setup({filler:150}),d=e.d,w=e.w;await e.listings();
 w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');
 d.querySelector('[data-lst-menu=plataforma]').click();e.change(e.option('plataforma','amazon'),false);await settle();
 d.querySelector('[data-lst-menu=layout]').click();
 e.change(d.querySelector('[data-lst-column=plataforma]'),false);e.change(d.querySelector('[data-lst-column=equipe]'),true);
 d.querySelector('[data-lst-excel]').click();await settle(10);
 const call=e.lists().at(-1);
 assert.deepEqual(call.params,{plataforma:'magalu,ml,shopee',estoque_de_venda:'1',todas:'1'});
 const sheet=w.__planilha;assert.match(sheet.name,/^anuncios-\d{4}-\d{2}-\d{2}\.xlsx$/);
 const xml=Buffer.from(sheet.bytes).toString('utf8'),data=xml.slice(xml.lastIndexOf('<sheetData>'),xml.lastIndexOf('</sheetData>'));
 const rows=[...data.matchAll(/<row r="\d+">(.*?)<\/row>/g)].map(m=>[...m[1].matchAll(/<t xml:space="preserve">(.*?)<\/t>|<v>(.*?)<\/v>/g)].map(x=>x[1]??Number(x[2])));
 assert.deepEqual(rows[0],['Conta','Equipe','Anúncio','Anúncio variação','Código do anúncio','Código do produto','Estoque anúncio','Estoque produto','Situação']);
 assert.equal(rows.length,1+156,'a lista inteira, não só a página');
 assert.deepEqual(rows.find(r=>r.includes('MLB5556040565')),['atlas','Equipe 1','MLB5556040565','dg088.ci+a001.ci','dg088.ci+a001.ci',1216,472,'Vinculado']);
 assert.match(e.notice(),/Planilha com 156 anúncios baixada/);
});

// Prévia 165 (M-941, 15/12/2026): o cadastro Equipe (Cadastros › Venda › Equipe) vem com a lista (equipes_cadastro).
const M941=[{id:'1',nome:'Londres'},{id:'2',nome:'Equipe 2'},{id:'3',nome:'Equipe 10'},{id:'4',nome:'África & Cia'}];
test('M-941: the Equipes filter, the Equipe column and its Excel show the name of the cadastro in A–Z (Equipe 2 before Equipe 10); the address keeps the number; an account with no team is "—", empty in the Excel',async()=>{
 const f=fake();f.equipes=M941;
 const e=await setupCom(f),d=e.d,w=e.w;await e.listings();
 w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');
 d.querySelector('[data-lst-menu=equipe]').click();
 assert.deepEqual(e.menuLabels(),['África & Cia','Equipe 2','Equipe 10','Londres']);
 assert.deepEqual([...d.querySelectorAll('[data-lst-menu-box] [data-lst-option]')].map(x=>x.value),['4','2','3','1'],'o valor é o número');
 e.change(e.option('equipe','1'),false);await settle();
 assert.equal(e.last().equipe.split(',').sort().join(),'2,3,4','vai o número');
 assert.equal(d.querySelector('[data-lst-menu=equipe]').textContent,'Equipes (3)');
 d.querySelector('[data-lst-all=equipe]').click();await settle();assert.equal(e.last().equipe,undefined);
 d.querySelector('[data-lst-menu=layout]').click();
 e.change(d.querySelector('[data-lst-column=equipe]'),true);await settle();
 const col=nome=>[...d.querySelectorAll('table.lst-grid thead th')].findIndex(th=>th.textContent.trim()===nome);
 const porConta=()=>Object.fromEntries([...d.querySelectorAll('table.lst-grid tbody tr')].map(tr=>[tr.children[col('Conta')].textContent,tr.children[col('Equipe')].textContent]));
 assert.deepEqual(porConta(),{kfa:'—',VR:'Equipe 10',atlas:'Londres',Atlas:'Londres',barbosa:'Equipe 2'});
 d.querySelector('[data-lst-excel]').click();await settle(10);
 const xml=Buffer.from(w.__planilha.bytes).toString('utf8'),data=xml.slice(xml.lastIndexOf('<sheetData>'),xml.lastIndexOf('</sheetData>'));
 assert.match(data,/>Londres</);assert.match(data,/>Equipe 10</);assert.doesNotMatch(data,/<t xml:space="preserve">[123]<\/t>/);
 // Renomeada no cadastro, sem código novo: a próxima leitura da lista já mostra o nome novo.
 e.f.equipes=M941.map(x=>x.id==='1'?{...x,nome:'Norte'}:x);
 await w.__anuTeste.reler();await settle(10);
 assert.equal(porConta().atlas,'Norte');
});
test('M-941: a number that is not in the cadastro shows "—" in the column and in the filter, never the number; a team name is text, not HTML',async()=>{
 const f=fake();f.equipes=[{id:'1',nome:'<b>Um</b>'},{id:'2',nome:'Equipe 2'}];
 const e=await setupCom(f),d=e.d;await e.listings();
 d.querySelector('[data-lst-menu=layout]').click();e.change(d.querySelector('[data-lst-column=equipe]'),true);await settle();
 const i=[...d.querySelectorAll('table.lst-grid thead th')].findIndex(th=>th.textContent.trim()==='Equipe'),nomes=[...d.querySelectorAll('table.lst-grid tbody tr')].map(tr=>tr.children[i].textContent);
 assert.ok(nomes.includes('<b>Um</b>')&&nomes.includes('—')&&!nomes.includes('3'));
 assert.equal(d.querySelector('table.lst-grid tbody b'),null);
 d.querySelector('[data-lst-menu=equipe]').click();assert.deepEqual(e.menuLabels(),['<b>Um</b>','Equipe 2']);
});

test('M-162: Atualizar geral — the visible accounts the person can mark, follows the job, waits for the copy and rereads the list',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.listings();
 Object.assign(w.__anuTeste.tempos,{tarefa:10,copia:10});
 e.f.jobs=[{id:'J1',status:'running',total:4,processed:1,result:{em_leitura:[{integration_id:'i-ml-atlas',conta:'atlas',plataforma:'ml'}],anuncios_lidos:10,fase:'lendo'}},
  {id:'J1',status:'running',total:4,processed:3,result:{em_leitura:[{integration_id:'i-mg-vr',conta:'VR',plataforma:'magalu'}],anuncios_lidos:250,fase:'lendo'}},
  {id:'J1',status:'succeeded',total:4,processed:4,finished_at:'2026-11-29T13:00:00Z',result:{contas:4,feitas:4,vinculos_criados:2,vinculos_movidos:1,aviso:null}}];
 e.f.refs=['2026-11-29T12:00:00Z','2026-11-29T12:00:00Z','2026-11-29T13:01:00Z'];
 const seen=[];e.f.onPoll=kind=>seen.push([kind,d.querySelector('[data-atualizar-faixa]').hidden,d.querySelector('[data-atualizar-faixa]').textContent]);
 d.querySelector('[data-atualizar-menu]').click();
 const menu=()=>d.querySelector('[data-atualizar-box]');
 assert.match(menu().textContent,/O que atualizar/);assert.match(menu().textContent,/Carregando as contas…/);
 await settle();
 const contas=e.f.calls.find(c=>c.path==='/api/anuncios/atualizar-contas/contas');assert.equal(contas.credentials,'same-origin');
 // M-815: o texto de cima, as cinco opções (Um anúncio já marcada) e a dica da opção marcada.
 assert.deepEqual([...menu().querySelectorAll('.catalog-bar-note')].map(p=>p.textContent),['Lê os anúncios na loja. No fim de toda leitura, vincula sozinho pelo código.','Lê só esse anúncio e já vincula, em segundos. Roda mesmo com outra leitura em andamento.']);
 const modes=[...menu().querySelectorAll('[data-atualizar-modo]')];
 assert.deepEqual(modes.map(r=>r.parentElement.textContent),['Um anúncio','Anúncios novos · todas as contas','Por conta · 0 marcadas','Geral · todas as visíveis (4 contas)','Só vincular · sem ler a loja'],'a kfa é visível, mas não vem em /contas');
 assert.ok(modes[0].checked,'Um anúncio já marcada');
 assert.ok(menu().querySelector('[data-atualizar-go]').disabled,'sem número, o botão espera');
 e.change(menu().querySelector('[data-atualizar-modo][value=geral]'),true);
 assert.equal(menu().querySelector('[data-atualizar-dica]').textContent,'Lê tudo de todas as contas e já vincula.');
 const go=menu().querySelector('[data-atualizar-go]');assert.equal(go.disabled,false);
 go.click();await settle();
 const post=e.posts('/api/anuncios/atualizar-contas');
 assert.equal(post.length,1);
 assert.deepEqual(post[0].body,{integration_ids:['i-ml-atlas','i-sh-atlas','i-sh-barbosa','i-mg-vr'],modo:'geral'});
 assert.equal(post[0].credentials,'same-origin');
 assert.equal(menu(),null,'o menu fecha');
 assert.match(e.notice(),/Atualizar começou: 4 contas\. A lista relê sozinha no fim\./);
 assert.equal(d.querySelector('[data-atualizar-rotulo]').textContent,'Atualizando…');
 await until(()=>/Atualizar terminou/.test(e.notice()),'o fim da atualização');
 assert.equal(e.notice(),'Atualizar terminou: 4 de 4 contas · 2 vínculos criados · 1 movido. A lista já mostra a leitura nova.');
 // A faixa mostrou a barra e as contas lendo agora, e depois "Lendo a cópia do DaVinci…".
 assert.ok(seen.some(([kind,hidden,text])=>kind==='job'&&!hidden&&text==='Atualizando 1 de 4 contas · lendo atlas · ML · 10 anúncios lidos'),JSON.stringify(seen));
 assert.ok(seen.some(([kind,hidden,text])=>kind==='reference'&&!hidden&&text==='Lendo a cópia do DaVinci…'),JSON.stringify(seen));
 assert.ok(e.f.calls.filter(c=>c.path==='/api/jobs/J1').length>=3);
 const releitura=e.posts('/api/erp-local/anuncios/releitura');
 assert.equal(releitura.length,1);assert.equal(releitura[0].headers['X-ERP-Local'],'1');
 assert.ok(e.f.calls.filter(c=>c.path==='/api/erp-local/reference').length>=3,'esperou a cópia passar da hora do fim');
 const lastRef=e.f.calls.map(c=>c.path).lastIndexOf('/api/erp-local/reference'),lastList=e.f.calls.map(c=>c.path).lastIndexOf('/api/erp-local/anuncios');
 assert.ok(lastList>lastRef,'relê a lista depois da cópia nova');
 assert.ok(d.querySelector('[data-atualizar-faixa]').hidden);assert.equal(d.querySelector('[data-atualizar-rotulo]').textContent,'Atualizar');
 assert.equal(w.sessionStorage.getItem('erp.produtos2.atualizar'),null);
 // A aba não grava nada no ERP: o único POST ao ERP é o pedido de releitura (que só lê o DaVinci).
 assert.deepEqual([...new Set(e.f.calls.filter(c=>c.method==='POST'&&c.path.startsWith('/api/erp-local/')).map(c=>c.path))],['/api/erp-local/anuncios/releitura']);
});

test('M-162: Atualizar por conta — only the marked accounts; 409 shows the DaVinci message; busy or no permission keeps it off',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 d.querySelector('[data-lst-menu=plataforma]').click();
 for(const p of ['amazon','magalu','ml'])e.change(e.option('plataforma',p),false);
 await settle();
 d.querySelector('[data-atualizar-menu]').click();await settle();
 const menu=()=>d.querySelector('[data-atualizar-box]');
 assert.equal(d.querySelector('[data-lst-menu-box]'),null,'um menu aberto por vez');
 assert.match(menu().textContent,/Geral · todas as visíveis \(2 contas\)/);
 e.change(menu().querySelector('[data-atualizar-modo][value=por_conta]'),true);
 assert.equal(menu().querySelector('[data-atualizar-dica]').textContent,'Lê tudo das contas marcadas e já vincula. Pode levar alguns minutos por conta.');
 assert.deepEqual([...menu().querySelectorAll('[data-atualizar-conta]')].map(i=>[i.parentElement.querySelector('.lst-atualizar-conta').textContent,i.checked]),[['Atlas · Shopee',false],['barbosa · Shopee',false]],'conta · plataforma, A–Z, nenhuma marcada');
 assert.ok(menu().querySelector('[data-atualizar-go]').disabled);
 e.change(menu().querySelector('[data-atualizar-conta="i-sh-barbosa"]'),true);
 assert.match(menu().textContent,/Por conta · 1 marcada/);
 assert.equal(menu().querySelector('[data-atualizar-go]').disabled,false);
 e.f.atualizarResp=[409,{detail:{code:'sync_already_running',message:'Já tem o Vincular rodando, de harry, desde 14:02. Tente quando terminar.'}}];
 menu().querySelector('[data-atualizar-go]').click();await settle();
 assert.deepEqual(e.posts('/api/anuncios/atualizar-contas')[0].body,{integration_ids:['i-sh-barbosa'],modo:'por_conta'});
 assert.ok(menu(),'o menu continua aberto');
 assert.match(menu().querySelector('.lst-erro').textContent,/Já tem o Vincular rodando, de harry, desde 14:02\. Tente quando terminar\./);
 assert.equal(e.f.calls.filter(c=>c.path.startsWith('/api/jobs/')).length,0);
 // Esc fecha e o foco volta ao botão.
 e.key(d.body,'Escape');assert.equal(menu(),null);assert.equal(d.activeElement,d.querySelector('[data-atualizar-menu]'));
 // Outra rodada em andamento ou sem a permissão de editar: o botão fica cinza, com o motivo.
 e.f.contasResp={...e.f.contasResp,em_andamento:{job_id:'X',message:'Já tem o Atualizar por conta rodando, de ana, desde 13:10. Tente quando terminar.'}};
 d.querySelector('[data-atualizar-menu]').click();await settle();
 // M-815: o "Um anúncio" roda mesmo assim; as opções que leem ou vinculam em massa esperam.
 assert.doesNotMatch(menu().textContent,/de ana, desde 13:10/);
 e.type(menu().querySelector('[data-atualizar-numero]'),'MLB8094781938');
 assert.equal(menu().querySelector('[data-atualizar-go]').disabled,false);
 for(const modo of ['novos','geral','so_vincular']){
  e.change(menu().querySelector(`[data-atualizar-modo][value=${modo}]`),true);
  assert.ok(menu().querySelector('[data-atualizar-go]').disabled,modo);assert.match(menu().textContent,/de ana, desde 13:10/);
 }
 d.body.click();assert.equal(menu(),null,'clique fora fecha');
 e.f.contasResp={...e.f.contasResp,em_andamento:null,pode_atualizar:false};
 d.querySelector('[data-atualizar-menu]').click();await settle();
 assert.ok(menu().querySelector('[data-atualizar-go]').disabled);assert.match(menu().textContent,/falta a permissão de editar Produtos/);
 // Quem só vê: o Enter no número também não manda nada (prévia na tela de 13/12).
 e.type(menu().querySelector('[data-atualizar-numero]'),'MLB8094781938');
 const antes=e.f.calls.filter(c=>c.path==='/api/anuncios/atualizar-um').length;
 e.key(menu().querySelector('[data-atualizar-numero]'),'Enter');await settle(10);
 assert.equal(e.f.calls.filter(c=>c.path==='/api/anuncios/atualizar-um').length,antes,'sem permissão, o Enter não envia');
 assert.ok(menu(),'o menu continua aberto');
});

test('M-163: Vincular with the suggestion — the menu texts, the search already filled, and the row turns "Vinculado · manual" until a newer copy',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const cell=e.cell('dg088-ci-a001-ci','Código do produto');
 cell.querySelector('[data-lst-vincular]').click();
 const pop=()=>d.querySelector('[data-lst-pop=vincular]');
 assert.equal(pop().getAttribute('role'),'dialog');
 assert.ok(!d.querySelector('.lst-frame').contains(pop()),'fora da moldura (não é cortado)');
 assert.equal(pop().querySelector('.lst-pop-title').textContent,'Vincular a um produto');
 assert.equal(pop().querySelector('[data-lst-vinc-anuncio]').textContent,'Anúncio dg088-ci-a001-ci · Código no anúncio: dg088.ci.a001.ci');
 assert.ok(e.cell('dg088-ci-a001-ci','Código do produto').classList.contains('is-open'));
 await settle(10);
 assert.equal(pop().querySelector('[data-lst-vinc-sugestao]').textContent,'Sugestão: dg088.ci+a001.ci tem o mesmo código do anúncio, só muda a pontuação.');
 const search=pop().querySelector('[data-lst-vinc-q]');
 assert.equal(search.getAttribute('placeholder'),'Buscar por SKU ou descrição...');
 assert.equal(search.value,'dg088.ci+a001.ci');assert.equal(d.activeElement,search);assert.equal(search.selectionStart,search.value.length,'cursor no fim');
 const asked=e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios/produtos');
 assert.deepEqual(asked.map(c=>c.params),[{chave_id:e.f.key('dg088-ci-a001-ci')},{chave_id:e.f.key('dg088-ci-a001-ci'),q:'dg088.ci+a001.ci'}]);
 const items=()=>[...pop().querySelectorAll('.lst-pop-item')].map(l=>[l.querySelector('.lst-pop-sku').textContent,l.querySelector('.lst-pop-nome').textContent,l.querySelector('input').checked]);
 assert.deepEqual(items(),[['dg088.ci+a001.ci','Kit DG088 + A001',false]]);
 assert.equal(pop().querySelector('[data-lst-vinc-foot]').textContent,'Só aparecem códigos cadastrados na tabela de produtos. Marque na lista ou digite o código inteiro e aperte Enter.');
 // Digitar busca outros (no menu, sem gravar nada).
 e.type(search,'dg');await wait(300);await settle();
 assert.equal(pop().querySelector('[data-lst-vinc-foot]').textContent,'Mostrando 50 de 122 produtos ativos. Digite para achar outro.');
 assert.equal(pop().querySelectorAll('.lst-pop-item').length,50);
 e.type(search,'zzz');await wait(300);await settle();
 assert.equal(pop().querySelector('[data-lst-vinc-foot]').textContent,'Nenhum produto com essa busca.');
 e.type(search,'dg088.ci+');await wait(300);await settle();
 e.change(pop().querySelector('[data-lst-vinc-item="p-kit"]'),true);
 assert.equal(pop(),null,'marcar fecha o menu');
 await settle(10);
 const post=e.posts('/api/vinculos/manual');
 assert.equal(post.length,1);
 assert.deepEqual(post[0].body,{integration_id:'i-mg-vr',external_id:'dg088-ci-a001-ci',variation_id:null,product_id:'p-kit'});
 assert.equal(post[0].credentials,'same-origin');
 assert.equal(e.text('dg088-ci-a001-ci','Situação'),'Vinculado');
 assert.equal(e.text('dg088-ci-a001-ci','Código do produto'),'dg088.ci+a001.ci · manual');
 assert.equal(e.text('dg088-ci-a001-ci','Estoque anúncio'),'512');
 assert.equal(e.text('dg088-ci-a001-ci','Estoque produto'),'512','o número da lista de Produtos');
 assert.match(e.notice(),/^Vinculado a dg088\.ci\+a001\.ci \(manual\)\. A Magalu ainda não publicou/);
 assert.equal(d.activeElement,e.cell('dg088-ci-a001-ci','Código do produto').querySelector('[data-lst-vincular]'),'o foco volta à célula');
 // A mesma cópia relida: a linha continua como a rota respondeu.
 e.w.__anuTeste.reler();await settle();
 assert.equal(e.text('dg088-ci-a001-ci','Código do produto'),'dg088.ci+a001.ci · manual');
 // Cópia mais nova que a gravação: vale a cópia (aqui o dublê ainda diz "Sem vínculo").
 e.f.captured='2099-01-01T00:00:00Z';e.w.__anuTeste.reler();await settle();
 assert.equal(e.text('dg088-ci-a001-ci','Situação'),'Sem vínculo');
 // "Antes: <SKU> (produto excluído)." e a busca pelo Código do anúncio até o primeiro ponto.
 e.cell('MLB777','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 assert.match(pop().textContent,/Antes: old\.sku \(produto excluído\)\./);
 assert.equal(pop().querySelector('[data-lst-vinc-sugestao]'),null);
 assert.equal(pop().querySelector('[data-lst-vinc-q]').value,'old');
 // Recusa da rota: o motivo aparece e a linha não muda.
 e.f.vincularResp=[409,{detail:{code:'produto_nao_ativo',message:'dg088 está inativo (I): só produto ativo pode ser vinculado.'}}];
 e.type(pop().querySelector('[data-lst-vinc-q]'),'dg088.ci');await wait(300);await settle();
 e.change(pop().querySelector('[data-lst-vinc-item="p-dg088"]'),true);await settle(10);
 assert.match(e.notice(),/só produto ativo pode ser vinculado/);assert.ok(d.getElementById('notice').classList.contains('error'));
 assert.equal(e.text('MLB777','Situação'),'Sem vínculo');
});

test('M-163: unchecking the product undoes the link and warns "Para voltar, marque o produto de novo."',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const button=e.cell('22499563693','Código do produto').querySelector('[data-lst-vincular]');
 assert.equal(button.textContent,'dg088.ci');
 button.click();await settle(10);
 const pop=()=>d.querySelector('[data-lst-pop=vincular]');
 assert.equal(pop().querySelector('[data-lst-vinc-anuncio]').textContent,'Anúncio 22499563693 · variação 219623382064 · Código no anúncio: dg088.ci');
 assert.equal(pop().querySelector('[data-lst-vinc-q]').value,'dg088.ci','no Vinculado, a busca no SKU atual');
 const current=pop().querySelector('[data-lst-vinc-item="p-dg088"]');assert.ok(current.checked);
 // Fora da busca, o produto do vínculo continua no alto, marcado.
 e.type(pop().querySelector('[data-lst-vinc-q]'),'dg201');await wait(300);await settle();
 assert.deepEqual([...pop().querySelectorAll('[data-lst-vinc-item]')].map(i=>[i.dataset.lstVincItem,i.checked]),[['p-dg088',true],['p-1',false]]);
 e.change(pop().querySelector('[data-lst-vinc-item="p-dg088"]'),false);
 assert.equal(pop(),null,'desmarcar fecha o menu');
 await settle(10);
 const post=e.posts('/api/vinculos/manual/desfazer');
 assert.equal(post.length,1);
 assert.deepEqual(post[0].body,{integration_id:'i-sh-barbosa',external_id:'22499563693',variation_id:'219623382064'});
 assert.equal(e.notice(),'Vínculo desfeito. Para voltar, marque o produto de novo. O Flex para de mandar esta variação.');
 assert.equal(e.text('22499563693','Situação'),'Sem vínculo');
 assert.equal(e.text('22499563693','Código do produto'),'Vincular');
 assert.equal(e.text('22499563693','Estoque anúncio'),'1.222','o anúncio fica com o último número enviado');
 assert.equal(d.activeElement,e.cell('22499563693','Código do produto').querySelector('[data-lst-vincular]'));
 e.cell('22499563693','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 assert.match(pop().textContent,/Para voltar, marque o produto de novo\./);
});

test('M-163: estoque virtual — "1.000" goes as 1000, saved on Enter or when the menu closes, never on each key',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const pop=()=>d.querySelector('[data-lst-pop=virtual]'),posts=()=>e.posts('/api/product-links/L2/estoque-virtual');
 const open=async()=>{e.cell('22499563693','Estoque anúncio').querySelector('[data-lst-virtual]').click();await settle(10);};
 await open();
 assert.equal(pop().getAttribute('role'),'dialog');
 const read=e.f.calls.filter(c=>c.path==='/api/product-links/L2/estoque-virtual'&&c.method==='GET');
 assert.equal(read.length,1);assert.equal(read[0].credentials,'same-origin');
 const on=()=>pop().querySelector('[data-lst-virtual-on]'),number=()=>pop().querySelector('[data-lst-virtual-n]'),notes=()=>[...pop().querySelectorAll('.lst-pop-note')].map(p=>p.textContent);
 assert.equal(on().parentElement.textContent,'Estoque virtual');assert.equal(number().parentElement.querySelector('span').textContent,'Número');
 assert.ok(number().disabled,'travado até marcar a caixinha');
 assert.deepEqual(notes(),['O anúncio recebe o menor entre o que receberia e este número.','Hoje o anúncio recebe 1.222.','O número sem o virtual foi lido agora no DaVinci.']);
 e.change(on(),true);
 assert.equal(number().disabled,false);assert.equal(d.activeElement,number());
 for(const typed of ['1','1.','1.0','1.00','1.000'])e.type(number(),typed);
 await settle();
 assert.equal(posts().length,0,'nada é gravado enquanto digita');
 assert.equal(notes()[1],'Sem o virtual o anúncio recebe 1.222; com ele, recebe 1.000.');
 e.key(number(),'Enter');await settle(10);
 assert.equal(posts().length,1);assert.deepEqual(posts()[0].body,{ligado:true,numero:1000});
 assert.equal(pop(),null);
 assert.equal(e.text('22499563693','Estoque anúncio'),'1.000 · virtual');
 assert.equal(e.notice(),'Estoque virtual ligado em 1.000: sem o virtual o anúncio recebe 1.222; com ele, recebe 1.000.');
 assert.equal(d.activeElement,e.cell('22499563693','Estoque anúncio').querySelector('[data-lst-virtual]'),'o foco volta à célula');
 // Reaberto: o que está gravado; "1,5" não vale (e não é enviado).
 await open();
 assert.ok(on().checked);assert.equal(number().value,'1000');
 assert.equal(notes()[1],'Sem o virtual o anúncio recebe 1.222; com ele, recebe 1.000.');
 e.type(number(),'1,5');e.key(number(),'Enter');await settle();
 assert.equal(posts().length,1);assert.ok(pop(),'continua aberto');
 assert.equal(pop().querySelector('[data-lst-virtual-erro]').textContent,'O número é inteiro, de peças: 1,5 não vale.');
 // Fechar clicando fora grava.
 e.type(number(),'7');d.body.click();await settle(10);
 assert.equal(posts().length,2);assert.deepEqual(posts()[1].body,{ligado:true,numero:7});
 assert.equal(e.text('22499563693','Estoque anúncio'),'7 · virtual');
 // Sem mudança, Esc fecha sem gravar e o foco volta à célula.
 await open();e.key(number(),'Escape');await settle();
 assert.equal(pop(),null);assert.equal(posts().length,2);
 assert.equal(d.activeElement,e.cell('22499563693','Estoque anúncio').querySelector('[data-lst-virtual]'));
 // Desmarcar e fechar com Esc: desliga (o último número fica guardado no DaVinci).
 await open();e.change(on(),false);assert.ok(number().disabled);assert.equal(notes()[1],'Hoje o anúncio recebe 1.222.');
 e.key(on(),'Escape');await settle(10);
 assert.deepEqual(posts()[2].body,{ligado:false,numero:null});
 assert.equal(e.text('22499563693','Estoque anúncio'),'1.222');
 // Rolar a lista fecha o menu.
 await open();await wait(170);
 d.querySelector('[data-lst-frame]').dispatchEvent(new e.w.Event('scroll'));
 assert.equal(pop(),null);assert.equal(posts().length,3);
});

test('M-163: row menus close on an outside click, with Esc (focus back to the cell) and when the list scrolls',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const open=async()=>{e.cell('dg088-ci-a001-ci','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);},pop=()=>d.querySelector('[data-lst-pop]');
 await open();assert.ok(pop());
 d.querySelector('.lst-pager').click();assert.equal(pop(),null,'clique fora');
 await open();e.key(pop().querySelector('[data-lst-vinc-q]'),'Escape');
 assert.equal(pop(),null);assert.equal(d.activeElement,e.cell('dg088-ci-a001-ci','Código do produto').querySelector('[data-lst-vincular]'),'Esc: o foco volta à célula');
 await open();await wait(170);
 pop().querySelector('.lst-pop-list').dispatchEvent(new e.w.Event('scroll'));assert.ok(pop(),'rolar dentro do menu não fecha');
 d.dispatchEvent(new e.w.Event('scroll'));assert.equal(pop(),null,'rolar a página fecha');
 // O mesmo botão abre e fecha; abrir outro fecha o anterior.
 await open();e.cell('dg088-ci-a001-ci','Código do produto').querySelector('[data-lst-vincular]').click();assert.equal(pop(),null);
 await open();e.cell('MLB777','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 assert.equal(d.querySelectorAll('[data-lst-pop]').length,1);assert.match(pop().textContent,/Anúncio MLB777/);
 assert.equal(e.posts('/api/vinculos/manual').length+e.posts('/api/vinculos/manual/desfazer').length,0,'abrir e fechar não grava');
});

// Revisão da leva (29/11): o nome do anúncio inteiro, colado da coluna, na busca da barra e do menu
// Vincular (o maior do DaVinci tem 189 letras). As duas caixas vão até 300, o mesmo que o ERP aceita.
test('M-162/M-163: the search takes a whole listing name (up to 300 letters, as the ERP) in the bar and in the Vincular menu',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const name=('Kit 3 Malas De Viagem Bordo P M G Rígida Polipropileno Com Rodinhas 360 Cadeado '.repeat(3)).slice(0,189).trim();
 const bar=()=>d.querySelector('#anuncios-bar [name=query]');
 assert.equal(bar().getAttribute('maxlength'),'300');
 e.type(bar(),name);await wait(300);await settle();
 assert.equal(e.last().q,name,'o nome inteiro vai ao ERP');
 assert.equal(d.querySelector('.lst-erro'),null);
 e.type(bar(),'x'.repeat(400));await wait(300);await settle();
 assert.equal(e.last().q.length,300,'nunca mais do que o ERP aceita');
 e.type(bar(),'');await wait(300);await settle();
 e.cell('dg088-ci-a001-ci','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 const search=d.querySelector('[data-lst-pop=vincular] [data-lst-vinc-q]');
 assert.equal(search.getAttribute('maxlength'),'300');
 e.type(search,'y'.repeat(400));await wait(300);await settle();
 assert.equal(e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios/produtos').at(-1).params.q.length,300);
});

// Revisão da leva (29/11): a resposta da lista chega enquanto a pessoa ainda digita (a espera de 250 ms
// da busca) e redesenha a aba: a caixa fica com o que foi digitado, não com a busca já enviada.
test('M-162: typing in the bar search never loses letters when the list answer redraws the tab',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.listings();
 const handle=e.f.handle;let hold=false,release=null;
 w.fetch=async(url,o)=>{const r=await handle(url,o);if(hold&&String(url).startsWith('/api/erp-local/anuncios?'))await new Promise(res=>{release=res;});return r;};
 const box=()=>d.querySelector('#anuncios-bar [name=query]');
 const type=v=>{const b=box();b.focus();b.value=v;b.setSelectionRange(v.length,v.length);b.dispatchEvent(new w.Event('input',{bubbles:true}));};
 hold=true;type('dg08');await wait(300);await settle();
 assert.equal(e.last().q,'dg08','a busca "dg08" saiu; a resposta ainda não chegou');
 type('dg088');hold=false;release();await settle();
 assert.equal(box().value,'dg088','a caixa continua com o que foi digitado');
 assert.equal(d.activeElement,box());assert.equal(box().selectionStart,5,'o cursor no fim');
 type('dg088x');await wait(300);await settle();
 assert.deepEqual(e.lists().map(c=>c.params.q).filter(Boolean),['dg08','dg088x']);
 assert.equal(box().value,'dg088x');
});

// Revisão da leva (29/11): as larguras do pedido (M-162 item 5) valem em qualquer tela. A tabela tem a
// largura exata das colunas à vista; sem isso o width:100% do .p2-grid espalhava a sobra por elas.
test('M-162: the table is exactly as wide as the visible columns, so the px of the request hold on a wide screen',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const table=()=>d.querySelector('table.lst-grid');
 // A Situação tem 160 desde 13/12 (M-812/M-813: "Produto não encontrado" não cabia inteiro em 120; 120 era desde 30/11, quando
 // "Nada a vincular" não cabia em 100).
 assert.equal(table().style.width,'1312px','a caixinha (32) e as 9 que abrem: 110+110+140+140+200+200+110+110+160');
 assert.equal(table().style.minWidth,'1312px');
 d.querySelector('[data-lst-menu=layout]').click();
 e.change(d.querySelector('[data-lst-column=equipe]'),true);
 assert.equal(table().style.width,'1384px','mais a Equipe (72)');
 e.change(d.querySelector('[data-lst-column=nome_anuncio]'),true);e.change(d.querySelector('[data-lst-column=nome_produto]'),true);
 assert.equal(table().style.width,'1864px','as 12 colunas e a caixinha');
 // Nenhuma coluna: a tabela da frase "Marque ao menos uma coluna no Layout." ocupa a moldura.
 d.querySelector('[data-lst-layout-none]').click();await settle();
 assert.equal(table().style.width,'');
 assert.match(table().textContent,/Marque ao menos uma coluna no Layout\./);
});

// Revisão da leva (29/11): cada gravação envia o estoque na hora; quando o envio não sai (EnvioOut com
// status que não é "ok"), a mensagem diz isso, com o detalhe do DaVinci, e não só "Vinculado a …".
test('M-163: Vincular and Desfazer say when the stock was not sent to the store (the envio of the route)',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.listings();
 const notice=d.getElementById('notice'),pop=()=>d.querySelector('[data-lst-pop=vincular]');
 const vinculo={id:'L9',product_id:'p-kit',integration_id:'i-mg-vr',external_id:'dg088-ci-a001-ci',variation_id:null,stock:0,last_sync_status:'fatal',last_sync_at:'2026-11-29T13:00:00Z',origem:'manual',produto_sku:'dg088.ci+a001.ci',produto_nome:'Kit DG088 + A001',produto_situacao:'A',situacao:'Vinculado',external_sku:'dg088.ci+a001.ci',updated_at:'2026-11-29T13:00:00Z'};
 const vincular=async envio=>{
  e.f.vincularResp=[200,{acao:'criado',vinculo,envio,aviso:null,avisos:[]}];
  e.cell('dg088-ci-a001-ci','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
  const item=pop().querySelector('[data-lst-vinc-item="p-kit"]');
  e.change(item,!item.checked);await settle(10);
 };
 // "falhou": o vínculo ficou gravado, o envio deu exceção → erro, com o detalhe.
 await vincular({job_id:'J9',status:'falhou',error_code:'envio_falhou',detalhe:'O vínculo foi gravado, mas o envio do estoque falhou: timeout',enviado:null});
 assert.equal(e.posts('/api/vinculos/manual').length,1);
 assert.equal(e.notice(),'Vinculado a dg088.ci+a001.ci (manual). O vínculo foi gravado, mas o envio do estoque falhou: timeout.');
 assert.ok(notice.classList.contains('error'));
 assert.equal(e.text('dg088-ci-a001-ci','Situação'),'Vinculado','a linha muda: o vínculo está gravado');
 // Pulado: aviso comum, com o motivo do DaVinci (a cópia nova traz a linha de volta a "Sem vínculo").
 e.f.captured='2099-01-01T00:00:00Z';e.w.__anuTeste.reler();await settle();
 assert.equal(e.text('dg088-ci-a001-ci','Código do produto'),'Vincular');
 await vincular({job_id:'J10',status:'skipped',error_code:'vacation_mode',detalhe:'modo férias ativo — push de estoque pausado',enviado:null});
 assert.equal(e.notice(),'Vinculado a dg088.ci+a001.ci (manual). O estoque não foi enviado à conta agora: o envio foi pulado (modo férias ativo — push de estoque pausado).');
 assert.ok(!notice.classList.contains('error'));
 // Enviado: a mensagem de sempre.
 e.f.captured='2099-01-02T00:00:00Z';e.w.__anuTeste.reler();await settle();
 await vincular({job_id:'J11',status:'ok',enviado:512});
 assert.equal(e.notice(),'Vinculado a dg088.ci+a001.ci (manual).');assert.ok(!notice.classList.contains('error'));
 // Desfazer que volta ao produto excluído envia 0: o envio com erro aparece como erro.
 const handle=e.f.handle;
 w.fetch=async(url,o)=>String(url)==='/api/vinculos/manual/desfazer'
  ?{ok:true,status:200,json:async()=>({acao:'voltou_ao_excluido',vinculo:{...vinculo,id:'L2',product_id:'p-old',produto_sku:'old.sku',produto_nome:'Velho',produto_situacao:'E',situacao:'Sem vínculo',origem:'automatico',stock:1222,last_sync_status:'retryable'},situacao:'Sem vínculo',desfeito_a_mao:false,envio:{job_id:'J12',status:'retryable',error_code:'timeout',detalhe:'A Shopee não respondeu.',enviado:0},estoque_no_anuncio:1222,aviso:null,avisos:[]})}
  :handle(url,o);
 e.cell('22499563693','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.change(pop().querySelector('[data-lst-vinc-item="p-dg088"]'),false);await settle(10);
 assert.equal(e.notice(),'Vínculo desfeito: o anúncio voltou a old.sku (produto excluído) e recebe 0. O estoque não foi enviado à conta agora: o envio deu erro e vai ser tentado de novo (A Shopee não respondeu).');
 assert.ok(notice.classList.contains('error'));
 assert.equal(e.text('22499563693','Situação'),'Sem vínculo');
});

// 30/11/2026 — Situação decidida pelo ERP. Sem o filtro de Situação, o que não há o que vincular fica fora da
// lista: o ERP diz quantos (fora_da_lista) e a tela mostra uma linha discreta com "Mostrar". As caixas desses
// abrem desmarcadas (é o "sem filtro" da Situação): a caixa diz o que a lista mostra.
// M-812 (12/12/2026): cinco valores — "Sem vínculo", "Vinculado", "Anúncio desativado" (marcadas de fábrica),
// "Produto não encontrado" (era "Nada a vincular · Produto excluído no Bling" ou "· Nenhum produto ativo com esse
// código"; a tela não cita o Bling) e "Nada a vincular" (encerrado na loja, não publicado na Magalu, sem código na
// loja, com o motivo). Os dois últimos ficam fora da lista, contados cada um (fora_por_situacao). "Avulso" saiu.
const FORA_DA_LISTA=[['MLB8001','Anúncio encerrado na loja'],['B0EXCLUIDO',null],['9002',null]];
test('Situação (M-812): "Produto não encontrado" and "Nada a vincular" stay out of the list with a discreet line that counts each; Mostrar sets the Situação filter to both (Voltar à lista undoes); only "Nada a vincular" has a motivo',async()=>{
 const e=await setup({situacoes:true}),d=e.d;await e.listings();
 const fora=()=>d.querySelector('[data-lst-fora]'),count=()=>d.querySelector('[data-lst-count]').textContent.split(' · ')[0],busca=()=>d.querySelector('#anuncios-bar [name=query]');
 const so=()=>d.querySelector('[data-lst-so-fora]'),layout=()=>d.querySelector('[data-lst-menu=layout]');
 // Sem o filtro de Situação: os três fora da lista, contados numa linha sob a barra, cada grupo com o seu nome.
 assert.deepEqual(e.last(),{estoque_de_venda:'1',offset:'0',limit:'100'});
 assert.equal(count(),'8 anúncios');
 assert.ok(FORA_DA_LISTA.every(([a])=>!e.anuncios().includes(a)));assert.ok(e.anuncios().includes('9001'),'o desativado continua na lista');
 assert.equal(fora().textContent,'2 anúncios com produto não encontrado e 1 anúncio sem nada a vincular estão fora da lista · Mostrar');
 assert.equal(fora().getAttribute('role'),'note');assert.ok(fora().classList.contains('lst-fora'));
 assert.ok(fora().previousElementSibling.matches('[data-atualizar-faixa]'),'logo abaixo da barra');
 assert.ok(d.querySelector('.anuncios-list').contains(fora())&&!d.querySelector('[data-lst-frame]').contains(fora()));
 const mostrar=()=>fora().querySelector('[data-lst-fora-mostrar]');
 assert.equal(mostrar().textContent,'Mostrar');assert.equal(mostrar().type,'button');assert.ok(mostrar().classList.contains('lst-link'));
 // A conta acompanha os outros filtros e a busca; o grupo que zera sai da frase.
 d.querySelector('[data-lst-menu=plataforma]').click();
 e.change(e.option('plataforma','amazon'),false);await settle();
 assert.equal(fora().textContent,'1 anúncio com produto não encontrado e 1 anúncio sem nada a vincular estão fora da lista · Mostrar');
 e.change(e.option('plataforma','shopee'),false);await settle();
 assert.equal(fora().textContent,'1 anúncio sem nada a vincular está fora da lista · Mostrar');
 // Nada marcado = nenhuma linha, sem perguntar ao ERP: nada fora da lista.
 d.querySelector('[data-lst-none=plataforma]').click();await settle();
 assert.equal(count(),'0 anúncios');assert.equal(fora(),null);
 d.querySelector('[data-lst-all=plataforma]').click();await settle();
 d.body.click();
 e.type(busca(),'nada.ci');await wait(300);await settle();
 assert.equal(count(),'0 anúncios');
 assert.equal(fora().textContent,'1 anúncio com produto não encontrado está fora da lista · Mostrar');
 e.type(busca(),'');await wait(300);await settle();
 assert.equal(fora().textContent,'2 anúncios com produto não encontrado e 1 anúncio sem nada a vincular estão fora da lista · Mostrar');
 // Sem o detalhe por grupo (ERP de antes da M-812), a linha diz só o total.
 const resposta=e.f.list;
 e.f.list=p=>{const r=resposta(p);delete r.fora_por_situacao;return r;};
 e.w.__anuTeste.reler();await settle();
 assert.equal(fora().textContent,'3 anúncios estão fora da lista (produto não encontrado ou nada a vincular) · Mostrar');
 e.f.list=resposta;e.w.__anuTeste.reler();await settle();
 // "Mostrar": a Situação fica só com "Produto não encontrado" e "Nada a vincular" (o filtro da própria aba), na
 // primeira página.
 assert.equal(so(),null);assert.ok(!layout().classList.contains('is-filtered'),'a lista de sempre não acende o Layout');
 const asked=e.lists().length;
 mostrar().click();
 assert.equal(fora(),null,'a linha some na hora, antes da resposta do ERP');
 // No lugar dela, o que a lista mostra agora e o caminho de volta (o foco vai para ele).
 assert.equal(so().textContent,'Mostrando só os anúncios com produto não encontrado ou sem nada a vincular · Voltar à lista');
 assert.equal(so().getAttribute('role'),'note');assert.ok(so().classList.contains('lst-fora'));
 assert.ok(so().previousElementSibling.matches('[data-atualizar-faixa]'),'no mesmo lugar');
 const voltar=()=>so().querySelector('[data-lst-fora-voltar]');
 assert.equal(voltar().textContent,'Voltar à lista');assert.equal(voltar().type,'button');assert.ok(voltar().classList.contains('lst-link'));
 assert.equal(d.activeElement,voltar());
 await settle();
 assert.equal(e.lists().length,asked+1);
 assert.deepEqual(e.last(),{situacao:'produto_nao_encontrado,nada_a_vincular',estoque_de_venda:'1',offset:'0',limit:'100'});
 assert.equal(fora(),null,'com o filtro de Situação nada fica fora');
 assert.equal(count(),'3 anúncios');
 assert.deepEqual(e.anuncios().sort(),FORA_DA_LISTA.map(([a])=>a).sort());
 assert.ok(layout().classList.contains('is-filtered'),'o Layout acende: o filtro também se desfaz lá');
 assert.equal(d.activeElement,voltar(),'o foco fica no "Voltar à lista" quando a resposta do ERP redesenha');
 // A Situação mostra o valor; no "Nada a vincular", o motivo escrito embaixo em letra discreta (não só na dica,
 // que pede o mouse). "Produto não encontrado" vai sem motivo e sem citar o Bling. As linhas têm o Vincular.
 for(const [anuncio,motivo] of FORA_DA_LISTA){
  const td=e.cell(anuncio,'Situação');
  if(motivo){
   assert.deepEqual(e.situacao(anuncio),['Nada a vincular',motivo]);
   const marca=td.querySelector('[data-lst-motivo]');
   assert.equal(td.title,`${motivo}.`);assert.ok(td.classList.contains('lst-motivo'));
   assert.ok(marca.classList.contains('lst-mark'));assert.equal(td.lastChild,marca);assert.equal(td.childNodes.length,2);
  }else{
   assert.deepEqual(e.situacao(anuncio),['Produto não encontrado',null]);
   assert.equal(td.title,'Produto não encontrado');assert.ok(!td.classList.contains('lst-motivo'));
  }
  assert.equal(e.text(anuncio,'Código do produto'),'Vincular');
 }
 assert.doesNotMatch(d.querySelector('table.lst-grid').textContent,/Bling/);
 // O motivo cabe na coluna de 160: a célula quebra a linha em vez de cortar com "…".
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
 for(const rule of ['.lst-grid>tbody>tr>td.lst-motivo{white-space:normal}','.lst-grid .lst-motivo>.lst-mark{display:block;white-space:normal}'])assert.ok(css.includes(rule),rule);
 assert.equal(d.querySelectorAll('table.lst-grid .badge').length,0,'Situação sem cor');
 // No Layout, o "Filtrar" da Situação: as cinco opções, só "Produto não encontrado" e "Nada a vincular" marcadas.
 d.querySelector('[data-lst-menu=layout]').click();
 assert.equal(d.querySelector('[data-lst-layout-filter=situacao]').textContent,'Filtro ligado');
 d.querySelector('[data-lst-layout-filter=situacao]').click();
 const boxes=()=>[...d.querySelectorAll('[data-lst-layout-box=situacao] label')].map(l=>[l.textContent,l.querySelector('input').value,l.querySelector('input').checked]);
 assert.deepEqual(boxes(),[['Sem vínculo','sem_vinculo',false],['Vinculado','vinculado',false],['Anúncio desativado','anuncio_desativado',false],['Produto não encontrado','produto_nao_encontrado',true],['Nada a vincular','nada_a_vincular',true]]);
 // Só os desativados.
 e.change(e.option('situacao','anuncio_desativado'),true);e.change(e.option('situacao','produto_nao_encontrado'),false);e.change(e.option('situacao','nada_a_vincular'),false);await settle();
 assert.equal(e.last().situacao,'anuncio_desativado');assert.deepEqual(e.anuncios(),['9001']);assert.equal(fora(),null);assert.equal(so(),null);
 assert.equal(e.text('9001','Situação'),'Anúncio desativado');
 // Um filtro de Situação que deixa os dois de fora não conta nada fora da lista.
 e.change(e.option('situacao','vinculado'),true);await settle();
 assert.equal(e.last().situacao,'vinculado,anuncio_desativado');assert.equal(fora(),null);assert.equal(so(),null);
 // Só um dos dois marcado é um filtro como outro qualquer: a lista traz só ele, sem a linha do "Mostrando só".
 e.change(e.option('situacao','vinculado'),false);e.change(e.option('situacao','anuncio_desativado'),false);e.change(e.option('situacao','produto_nao_encontrado'),true);await settle();
 assert.equal(e.last().situacao,'produto_nao_encontrado');assert.deepEqual(e.anuncios().sort(),['9002','B0EXCLUIDO']);assert.equal(so(),null);assert.equal(fora(),null);
 // Os dois marcados no Layout é o mesmo que o "Mostrar"; "Voltar à lista" leva à lista de sempre: a Situação como
 // abre, sem nada ao ERP.
 e.change(e.option('situacao','nada_a_vincular'),true);await settle();
 assert.equal(e.last().situacao,'produto_nao_encontrado,nada_a_vincular');assert.ok(so());
 d.body.click();
 const before=e.lists().length;
 voltar().click();
 assert.equal(so(),null,'some na hora');assert.equal(d.activeElement,layout(),'o "Mostrar" só volta com a resposta do ERP: o foco espera no Layout');
 await settle();
 assert.equal(e.lists().length,before+1);
 assert.deepEqual(e.last(),{estoque_de_venda:'1',offset:'0',limit:'100'});
 assert.equal(count(),'8 anúncios');
 assert.equal(fora().textContent,'2 anúncios com produto não encontrado e 1 anúncio sem nada a vincular estão fora da lista · Mostrar');
 assert.ok(!layout().classList.contains('is-filtered'));
 layout().click();
 assert.equal(d.querySelector('[data-lst-layout-filter=situacao]').textContent,'Filtrar');
 d.querySelector('[data-lst-layout-filter=situacao]').click();
 assert.deepEqual(boxes().map(([,,checked])=>checked),[true,true,true,false,false]);
});

test('Situação 30/11 (M-812): the Anúncio desativado, Produto não encontrado and Nada a vincular rows keep the Vincular of a row with no link',async()=>{
 const e=await setup({situacoes:true}),d=e.d;await e.listings();
 const pop=()=>d.querySelector('[data-lst-pop=vincular]'),pedidos=()=>e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios/produtos');
 // Anúncio desativado (o código genérico que era "Avulso"): na lista, Situação em texto, "Vincular" no Código do
 // produto e o estoque lido da conta (sem o menu do virtual).
 assert.equal(e.text('9001','Situação'),'Anúncio desativado');assert.equal(e.cell('9001','Situação').title,'Anúncio desativado');
 assert.equal(e.text('9001','Código do anúncio'),'xx1');assert.equal(e.text('9001','Anúncio variação'),'1');
 const vincular=e.cell('9001','Código do produto').querySelector('[data-lst-vincular]');
 assert.equal(vincular.textContent,'Vincular');assert.ok(vincular.classList.contains('lst-link'));
 assert.equal(e.text('9001','Estoque anúncio'),'5');assert.equal(e.cell('9001','Estoque anúncio').title,'Estoque lido da conta.');
 assert.equal(e.cell('9001','Estoque anúncio').querySelector('button'),null);
 assert.equal(e.text('9001','Estoque produto'),'—');
 vincular.click();await settle(10);
 assert.equal(pop().querySelector('[data-lst-vinc-anuncio]').textContent,'Anúncio 9001 · variação 1 · Código no anúncio: xx1');
 assert.equal(pedidos()[0].params.chave_id,e.f.key('9001'));
 assert.equal(pop().querySelector('[data-lst-vinc-q]').value,'xx1');
 e.type(pop().querySelector('[data-lst-vinc-q]'),'dg088.ci');await wait(300);await settle();
 e.change(pop().querySelector('[data-lst-vinc-item="p-dg088"]'),true);await settle(10);
 assert.deepEqual(e.posts('/api/vinculos/manual')[0].body,{integration_id:'i-sh-barbosa',external_id:'9001',variation_id:'1',product_id:'p-dg088'});
 assert.equal(e.text('9001','Situação'),'Vinculado');assert.equal(e.text('9001','Código do produto'),'dg088.ci · manual');
 assert.match(e.notice(),/^Vinculado a dg088\.ci \(manual\)\./);assert.doesNotMatch(e.notice(),/próxima leitura/,'o desativado já está na lista');
 // Produto não encontrado (trazidos pelo "Mostrar"): o mesmo menu, com o "Antes:" do produto excluído.
 d.querySelector('[data-lst-fora-mostrar]').click();await settle();
 assert.equal(e.cell('B0EXCLUIDO','Estoque anúncio').querySelector('button'),null,'fora do Vinculado, sem o menu do virtual');
 d.querySelector('[data-lst-menu=layout]').click();e.change(d.querySelector('[data-lst-column=nome_produto]'),true);d.body.click();
 assert.equal(e.text('B0EXCLUIDO','Descrição do produto'),'—');
 e.cell('B0EXCLUIDO','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 assert.equal(pop().querySelector('[data-lst-vinc-anuncio]').textContent,'Anúncio B0EXCLUIDO · Código no anúncio: velho.sp');
 assert.match(pop().textContent,/Antes: velho\.sp \(produto excluído\)\./);
 assert.equal(pop().querySelector('[data-lst-vinc-q]').value,'velho');
 e.type(pop().querySelector('[data-lst-vinc-q]'),'dg088.ci+');await wait(300);await settle();
 e.change(pop().querySelector('[data-lst-vinc-item="p-kit"]'),true);await settle(10);
 assert.deepEqual(e.posts('/api/vinculos/manual')[1].body,{integration_id:'i-am-kfa',external_id:'velho.sp',variation_id:'B0EXCLUIDO',product_id:'p-kit'});
 // A linha muda na hora com a resposta da rota; o motivo de antes não fica na dica.
 assert.equal(e.text('B0EXCLUIDO','Situação'),'Vinculado');assert.equal(e.cell('B0EXCLUIDO','Situação').title,'Vinculado');
 // Para o ERP (a cópia) ele ainda é "Produto não encontrado": a mensagem diz quando entra na lista de sempre.
 assert.match(e.notice(),/^Vinculado a dg088\.ci\+a001\.ci \(manual\)\. .*O anúncio só entra na lista na próxima leitura da cópia do DaVinci \(em até 1 hora\); até lá continua contado fora da lista\.$/);
 assert.ok(!d.getElementById('notice').classList.contains('error'));
 assert.equal(e.text('B0EXCLUIDO','Código do produto'),'dg088.ci+a001.ci · manual');
 assert.equal(e.text('B0EXCLUIDO','Descrição do produto'),'Kit DG088 + A001');
 // As outras duas continuam como estavam, com o Vincular.
 for(const [anuncio,situacao] of [['MLB8001','Nada a vincular'],['9002','Produto não encontrado']]){assert.equal(e.situacao(anuncio)[0],situacao);assert.equal(e.cell(anuncio,'Código do produto').querySelector('[data-lst-vincular]').textContent,'Vincular');}
});

test('Situação 30/11: the Excel follows the list and brings the Motivo beside the Situação when it has a "Nada a vincular"',async()=>{
 const e=await setup({situacoes:true}),d=e.d,w=e.w;await e.listings();
 w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');
 const planilha=async()=>{
  d.querySelector('[data-lst-excel]').click();await settle(10);
  const xml=Buffer.from(w.__planilha.bytes).toString('utf8'),data=xml.slice(xml.lastIndexOf('<sheetData>'),xml.lastIndexOf('</sheetData>'));
  return [...data.matchAll(/<row r="\d+">(.*?)<\/row>/g)].map(m=>[...m[1].matchAll(/<t xml:space="preserve">(.*?)<\/t>|<v>(.*?)<\/v>/g)].map(x=>x[1]??Number(x[2])));
 };
 const colunas=['Plataforma','Conta','Anúncio','Anúncio variação','Código do anúncio','Código do produto','Estoque anúncio','Estoque produto','Situação'];
 // Sem o filtro: a planilha é a lista (sem os "Produto não encontrado" e "Nada a vincular"), com "Anúncio
 // desativado" na Situação e sem a coluna Motivo.
 let rows=await planilha();
 assert.deepEqual(e.lists().at(-1).params,{estoque_de_venda:'1',todas:'1'});
 assert.deepEqual(rows[0],colunas);
 assert.equal(rows.length,1+8);
 assert.deepEqual(rows.find(r=>r.includes('9001')),['Shopee','barbosa','9001','1','xx1',5,'Anúncio desativado']);
 assert.ok(!rows.some(r=>r.includes('Nada a vincular')||r.includes('Produto não encontrado')));
 assert.match(e.notice(),/Planilha com 8 anúncios baixada/);
 // Com os dois na lista: a Situação e, ao lado, o Motivo (só o "Nada a vincular" tem; o Excel sai com os textos da
 // tela, sem citar o Bling).
 d.querySelector('[data-lst-fora-mostrar]').click();await settle();
 rows=await planilha();
 assert.deepEqual(e.lists().at(-1).params,{situacao:'produto_nao_encontrado,nada_a_vincular',estoque_de_venda:'1',todas:'1'});
 assert.deepEqual(rows[0],[...colunas,'Motivo']);
 // As células vazias não vão ao arquivo: a Situação (e o Motivo, quando tem) são o fim da linha.
 const situ=r=>[r[2],...r.slice(r.findIndex(v=>['Produto não encontrado','Nada a vincular','Vinculado'].includes(v)))];
 assert.deepEqual(rows.slice(1).map(situ),[['B0EXCLUIDO','Produto não encontrado'],['MLB8001','Nada a vincular','Anúncio encerrado na loja'],['9002','Produto não encontrado']]);
 assert.deepEqual(rows.find(r=>r.includes('B0EXCLUIDO')),['Amazon','kfa','B0EXCLUIDO','velho.sp',0,'Produto não encontrado'],'o produto excluído não vai como Código do produto');
 assert.ok(!rows.flat().some(v=>String(v).includes('Bling')));
 // Vinculado agora na tela (a cópia ainda diz "Produto não encontrado"): a planilha leva a linha como a tela mostra.
 e.cell('9002','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.type(d.querySelector('[data-lst-pop=vincular] [data-lst-vinc-q]'),'dg088.ci');await wait(300);await settle();
 e.change(d.querySelector('[data-lst-pop=vincular] [data-lst-vinc-item="p-dg088"]'),true);await settle(10);
 assert.equal(e.text('9002','Situação'),'Vinculado');
 rows=await planilha();
 assert.deepEqual(situ(rows.find(r=>r.includes('9002'))),['9002','Vinculado']);
 assert.deepEqual(rows[0],[...colunas,'Motivo'],'o "Nada a vincular" continua com o motivo');
 // Sem a coluna Situação no Layout, o Motivo não vai sozinho.
 d.querySelector('[data-lst-menu=layout]').click();e.change(d.querySelector('[data-lst-column=situacao]'),false);
 rows=await planilha();
 assert.deepEqual(rows[0],colunas.slice(0,-1));
 assert.ok(!rows.some(r=>r.includes('Nada a vincular')||r.includes('Motivo')));
});

// Achados da revisão de 30/11 (cada um reproduzido antes da correção); M-812 (12/12): cinco caixas.
test('Situação 30/11 (M-812): the boxes say what the list shows — "Produto não encontrado" and "Nada a vincular" open unchecked, and the five checked list (and export) everything',async()=>{
 const e=await setup({situacoes:true}),d=e.d,w=e.w;await e.listings();
 w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');
 const fora=()=>d.querySelector('[data-lst-fora]'),count=()=>d.querySelector('[data-lst-count]').textContent.split(' · ')[0],layout=()=>d.querySelector('[data-lst-menu=layout]');
 const boxes=()=>[...d.querySelectorAll('[data-lst-layout-box=situacao] input')].map(i=>i.checked);
 const TODAS='sem_vinculo,vinculado,anuncio_desativado,produto_nao_encontrado,nada_a_vincular';
 // Como abre: nada vai ao ERP, o Layout apagado, "Filtrar" (não "Filtro ligado") e as duas caixas de fora desmarcadas.
 assert.deepEqual(e.last(),{estoque_de_venda:'1',offset:'0',limit:'100'});assert.equal(count(),'8 anúncios');
 assert.ok(!layout().classList.contains('is-filtered'));
 layout().click();
 assert.equal(d.querySelector('[data-lst-layout-filter=situacao]').textContent,'Filtrar');
 d.querySelector('[data-lst-layout-filter=situacao]').click();
 assert.deepEqual(boxes(),[true,true,true,false,false]);
 // Marcar as que faltavam nunca encolhe a lista: cada uma vai ao ERP e as linhas dela entram.
 e.change(e.option('situacao','nada_a_vincular'),true);await settle();
 assert.equal(e.last().situacao,'sem_vinculo,vinculado,anuncio_desativado,nada_a_vincular');
 assert.equal(count(),'9 anúncios');assert.equal(fora(),null,'um filtro ligado não conta nada fora');
 e.change(e.option('situacao','produto_nao_encontrado'),true);await settle();
 assert.equal(e.last().situacao,TODAS);
 assert.equal(count(),'11 anúncios');assert.equal(e.anuncios().length,11);
 assert.ok(FORA_DA_LISTA.every(([a])=>e.anuncios().includes(a)));
 assert.equal(fora(),null,'nada fora da lista');assert.equal(d.querySelector('[data-lst-so-fora]'),null);
 assert.deepEqual(boxes(),[true,true,true,true,true]);
 assert.ok(layout().classList.contains('is-filtered'),'não é a lista de sempre: o Layout acende');
 assert.equal(d.querySelector('[data-lst-layout-filter=situacao]').textContent,'Filtro ligado');
 // Tirar uma das outras com as cinco marcadas: 10 linhas; marcar de volta: 11.
 e.change(e.option('situacao','anuncio_desativado'),false);await settle();
 assert.equal(e.last().situacao,'sem_vinculo,vinculado,produto_nao_encontrado,nada_a_vincular');assert.equal(count(),'10 anúncios');
 e.change(e.option('situacao','anuncio_desativado'),true);await settle();
 assert.equal(count(),'11 anúncios');
 // "Limpar" = nenhuma linha, sem perguntar ao ERP; "Marcar todas" = tudo.
 const asked=e.lists().length;
 d.querySelector('[data-lst-none=situacao]').click();await settle();
 assert.equal(count(),'0 anúncios');assert.equal(e.lists().length,asked);assert.equal(fora(),null);
 d.querySelector('[data-lst-all=situacao]').click();await settle();
 assert.equal(e.last().situacao,TODAS);assert.equal(count(),'11 anúncios');
 // O Excel com as cinco: a lista inteira, com o Motivo, nos textos da tela (sem o Bling, sem "Avulso").
 d.body.click();
 d.querySelector('[data-lst-excel]').click();await settle(10);
 assert.deepEqual(e.lists().at(-1).params,{situacao:TODAS,estoque_de_venda:'1',todas:'1'});
 const xml=Buffer.from(w.__planilha.bytes).toString('utf8');
 assert.match(e.notice(),/Planilha com 11 anúncios baixada/);
 for(const texto of ['Motivo','Anúncio desativado','Produto não encontrado','Nada a vincular','Vinculado','Sem vínculo','Anúncio encerrado na loja'])assert.ok(xml.includes(`>${texto}<`),texto);
 assert.doesNotMatch(xml,/Bling|Avulso/);
 // Desmarcar as duas é a lista de sempre de novo: nada ao ERP, a linha discreta e o Layout apagado.
 layout().click();d.querySelector('[data-lst-layout-filter=situacao]').click();
 e.change(e.option('situacao','nada_a_vincular'),false);e.change(e.option('situacao','produto_nao_encontrado'),false);await settle();
 assert.deepEqual(e.last(),{estoque_de_venda:'1',offset:'0',limit:'100'});assert.equal(count(),'8 anúncios');
 assert.equal(fora().textContent,'2 anúncios com produto não encontrado e 1 anúncio sem nada a vincular estão fora da lista · Mostrar');
 assert.ok(!layout().classList.contains('is-filtered'));
 // A aba Produto x Anúncio usa os mesmos filtros sem esse "sem filtro" próprio: nada muda lá.
 d.body.click();
 d.querySelector('[data-products-view=product_ads]').click();await settle();
 assert.ok(!d.querySelector('[data-lst-menu=layout]').classList.contains('is-filtered'));
 assert.equal(d.querySelector('[data-lst-fora]'),null);assert.equal(d.querySelector('[data-lst-so-fora]'),null);
});

test('Situação 30/11: Mostrar and Voltar à lista keep the keyboard focus when the list redraws',async()=>{
 const e=await setup({situacoes:true,filler:150}),d=e.d;await e.listings();
 const mostrar=()=>d.querySelector('[data-lst-fora-mostrar]'),voltar=()=>d.querySelector('[data-lst-fora-voltar]');
 mostrar().focus();
 const antes=mostrar();
 e.w.__anuTeste.reler();await settle();
 assert.notEqual(mostrar(),antes,'a aba foi redesenhada');
 assert.equal(d.activeElement,mostrar(),'o foco fica no Mostrar (antes ia para o body)');
 // Da página 2, "Mostrar" vai à primeira; "Voltar à lista" também.
 d.querySelector('[data-lst-page="1"]').click();await settle();
 assert.equal(e.last().offset,'100');assert.ok(mostrar(),'a linha em toda página');
 mostrar().click();await settle();
 assert.deepEqual(e.last(),{situacao:'produto_nao_encontrado,nada_a_vincular',estoque_de_venda:'1',offset:'0',limit:'100'});
 assert.equal(d.activeElement,voltar());
 e.w.__anuTeste.reler();await settle();
 assert.equal(d.activeElement,voltar());
 voltar().click();await settle();
 assert.deepEqual(e.last(),{estoque_de_venda:'1',offset:'0',limit:'100'});
 assert.equal(voltar(),null);assert.ok(mostrar());
 assert.equal(d.activeElement,d.querySelector('[data-lst-menu=layout]'));
});

test('Situação 30/11 (M-812): undoing a link shows again the Situação the ERP gave (Anúncio desativado, Produto não encontrado, Nada a vincular and its motivo), not the "Sem vínculo" of the route — unless it was undone by hand',async()=>{
 const e=await setup({situacoes:true}),d=e.d;await e.listings();
 const pop=()=>d.querySelector('[data-lst-pop=vincular]');
 const vincular=async(anuncio,busca,item)=>{
  e.cell(anuncio,'Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
  e.type(pop().querySelector('[data-lst-vinc-q]'),busca);await wait(300);await settle();
  e.change(pop().querySelector(`[data-lst-vinc-item="${item}"]`),true);await settle(10);
  assert.equal(e.text(anuncio,'Situação'),'Vinculado');
 };
 const desfazer=async(anuncio,item)=>{
  e.cell(anuncio,'Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
  const box=pop().querySelector(`[data-lst-vinc-item="${item}"]`);assert.ok(box.checked);
  e.change(box,false);await settle(10);
 };
 // Anúncio desativado: vinculado à mão e desfeito volta a "Anúncio desativado" (a rota do DaVinci responde "Sem
 // vínculo").
 await vincular('9001','dg088.ci','p-dg088');
 await desfazer('9001','p-dg088');
 assert.equal(e.posts('/api/vinculos/manual/desfazer').length,1);
 assert.equal(e.text('9001','Situação'),'Anúncio desativado');assert.equal(e.cell('9001','Situação').title,'Anúncio desativado');
 assert.equal(e.text('9001','Código do produto'),'Vincular');
 assert.match(e.notice(),/^Vínculo desfeito\. Para voltar, marque o produto de novo\./);
 // Relendo a mesma cópia continua "Anúncio desativado"; e o filtro só "Anúncio desativado" mostra a linha assim.
 e.w.__anuTeste.reler();await settle();
 assert.equal(e.text('9001','Situação'),'Anúncio desativado');
 d.querySelector('[data-lst-menu=layout]').click();d.querySelector('[data-lst-layout-filter=situacao]').click();
 d.querySelector('[data-lst-none=situacao]').click();e.change(e.option('situacao','anuncio_desativado'),true);await settle();
 assert.deepEqual(e.anuncios(),['9001']);assert.equal(e.text('9001','Situação'),'Anúncio desativado');
 // O menu continua dizendo como voltar.
 d.body.click();
 e.cell('9001','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 assert.match(pop().textContent,/Para voltar, marque o produto de novo\./);
 d.body.click();
 // Produto não encontrado que a cópia dava sem vínculo: o vínculo feito agora é só apagado (a rota não marca
 // "desfeito à mão") e a linha volta a "Produto não encontrado" (sem motivo).
 d.querySelector('[data-lst-menu=layout]').click();d.querySelector('[data-lst-layout-filter=situacao]').click();
 e.change(e.option('situacao','anuncio_desativado'),false);e.change(e.option('situacao','produto_nao_encontrado'),true);e.change(e.option('situacao','nada_a_vincular'),true);await settle();
 d.body.click();
 e.f.desfazerResp={acao:'apagado',vinculo:null,situacao:'Sem vínculo',desfeito_a_mao:false,envio:null,estoque_no_anuncio:512,aviso:null,avisos:['O anúncio fica com o último estoque enviado (512).']};
 await vincular('9002','dg088.ci','p-dg088');
 assert.equal(e.cell('9002','Situação').title,'Vinculado');
 await desfazer('9002','p-dg088');
 assert.deepEqual(e.situacao('9002'),['Produto não encontrado',null]);
 assert.equal(e.cell('9002','Situação').title,'Produto não encontrado');
 assert.equal(e.text('9002','Código do produto'),'Vincular');
 assert.equal(e.notice(),'Vínculo desfeito. O anúncio fica com o último estoque enviado (512).');
 // Desfeito à mão (a rota marca e diz "Para voltar, marque o produto de novo"): pela regra do ERP a linha
 // fica "Sem vínculo", à vista, seja qual for o motivo que a cópia dava; o motivo de antes sai da dica.
 e.f.desfazerResp=null;
 await vincular('MLB8001','dg088.ci','p-dg088');
 await desfazer('MLB8001','p-dg088');
 assert.deepEqual(e.situacao('MLB8001'),['Sem vínculo',null]);assert.equal(e.cell('MLB8001','Situação').title,'Sem vínculo');
 assert.equal(e.text('MLB8001','Código do produto'),'Vincular');
 assert.match(e.notice(),/^Vínculo desfeito\. Para voltar, marque o produto de novo\./);
 e.cell('MLB8001','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 assert.match(pop().textContent,/Para voltar, marque o produto de novo\./);
 d.body.click();
 e.w.__anuTeste.reler();await settle();
 assert.equal(e.text('MLB8001','Situação'),'Sem vínculo','a mesma cópia relida não desfaz');
 assert.deepEqual(e.situacao('9002'),['Produto não encontrado',null]);
 // Quem a cópia dava como "Vinculado" fica com o "Sem vínculo" da rota até a cópia nova (M-163).
 d.querySelector('[data-lst-fora-voltar]').click();await settle();
 await desfazer('22499563693','p-dg088');
 assert.equal(e.text('22499563693','Situação'),'Sem vínculo');assert.equal(e.cell('22499563693','Situação').title,'Sem vínculo');
 // Cópia mais nova: vale de novo só o que o ERP diz.
 e.f.captured='2027-01-01T00:00:00Z';e.w.__anuTeste.reler();await settle();
 assert.equal(e.text('9001','Situação'),'Anúncio desativado');assert.equal(e.text('22499563693','Situação'),'Vinculado');
});

// 30/11/2026, 2ª leva — o grupo fora da lista passou a se chamar "Nada a vincular" (chave nada_a_vincular: a
// tela não manda mais a de antes) e ganhou dois motivos: "Anúncio não publicado na Magalu" (o DaVinci vincula
// sozinho no dia em que a Magalu publicar) e "Anúncio sem código na loja". O vínculo desfeito à mão o ERP dá
// como "Sem vínculo", seja qual for o código: fica na lista, com o "Para voltar, marque o produto de novo".
function segundaLevaRows(){
 return [
  linha('i-mg-vr',{anuncio:'b043-12-20',nome_anuncio:'Mala bloqueada na Magalu',sku_anuncio:'b043.12.20',situacao:'Nada a vincular',motivo:'Anúncio não publicado na Magalu',estoque_anuncio:4}),
  linha('i-ml-atlas',{anuncio:'MLB8002',nome_anuncio:'Adesivo sem código',situacao:'Nada a vincular',motivo:'Anúncio sem código na loja',estoque_anuncio:1}),
  linha('i-sh-atlas',{anuncio:'9003',variacao:'2',nome_anuncio:'Desfeito à mão',desfeito_a_mao:true,estoque_anuncio:2}),
 ];
}
test('Situação 30/11 (2ª leva): the hidden group is "Nada a vincular" (new key and texts), with the Magalu and the no-code motivos; a link undone by hand stays in the list as "Sem vínculo"',async()=>{
 const e=await setup({situacoes:true}),d=e.d,w=e.w;
 e.f.rows.push(...segundaLevaRows());
 await e.listings();
 w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');
 const fora=()=>d.querySelector('[data-lst-fora]'),so=()=>d.querySelector('[data-lst-so-fora]'),count=()=>d.querySelector('[data-lst-count]').textContent.split(' · ')[0];
 const pop=()=>d.querySelector('[data-lst-pop=vincular]'),tela=()=>d.querySelector('.anuncios-list').textContent;
 // Como abre: nada ao ERP; os três "Nada a vincular" e os dois "Produto não encontrado" (M-812) fora, contados.
 assert.deepEqual(e.last(),{estoque_de_venda:'1',offset:'0',limit:'100'});
 assert.equal(count(),'9 anúncios');
 assert.equal(fora().textContent,'2 anúncios com produto não encontrado e 3 anúncios sem nada a vincular estão fora da lista · Mostrar');
 assert.ok(['b043-12-20','MLB8002'].every(a=>!e.anuncios().includes(a)),'o não publicado na Magalu e o sem código ficam fora');
 // O desfeito à mão está na lista, "Sem vínculo" mesmo sem código, e o menu diz como voltar.
 assert.ok(e.anuncios().includes('9003'));
 assert.equal(e.text('9003','Situação'),'Sem vínculo');assert.equal(e.text('9003','Código do anúncio'),'—');
 assert.equal(e.text('9003','Código do produto'),'Vincular');
 e.cell('9003','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 assert.match(pop().textContent,/Para voltar, marque o produto de novo\./);
 d.body.click();
 // Um só fora da lista: no singular.
 d.querySelector('[data-lst-menu=plataforma]').click();
 d.querySelector('[data-lst-none=plataforma]').click();e.change(e.option('plataforma','magalu'),true);await settle();
 assert.equal(e.last().plataforma,'magalu');
 assert.equal(fora().textContent,'1 anúncio sem nada a vincular está fora da lista · Mostrar');
 d.querySelector('[data-lst-all=plataforma]').click();await settle();
 d.body.click();
 assert.doesNotMatch(tela(),/sem produto/i);
 // "Mostrar": só os dois de fora, pelas chaves novas.
 fora().querySelector('[data-lst-fora-mostrar]').click();
 assert.equal(so().textContent,'Mostrando só os anúncios com produto não encontrado ou sem nada a vincular · Voltar à lista');
 await settle();
 assert.deepEqual(e.last(),{situacao:'produto_nao_encontrado,nada_a_vincular',estoque_de_venda:'1',offset:'0',limit:'100'});
 assert.equal(count(),'5 anúncios');assert.equal(fora(),null);
 assert.deepEqual(e.anuncios().sort(),['9002','B0EXCLUIDO','MLB8001','MLB8002','b043-12-20']);
 // A Situação com o nome novo e, embaixo e na dica, o motivo; a linha continua com o Vincular.
 for(const [anuncio,motivo] of [['b043-12-20','Anúncio não publicado na Magalu'],['MLB8002','Anúncio sem código na loja']]){
  assert.deepEqual(e.situacao(anuncio),['Nada a vincular',motivo]);
  assert.equal(e.cell(anuncio,'Situação').title,`${motivo}.`);
  assert.equal(e.text(anuncio,'Código do produto'),'Vincular');
 }
 assert.deepEqual(e.situacao('9002'),['Produto não encontrado',null]);assert.equal(e.text('9002','Código do produto'),'Vincular');
 // No Layout, as duas últimas caixas da Situação ("Produto não encontrado" e "Nada a vincular") são as marcadas.
 d.querySelector('[data-lst-menu=layout]').click();d.querySelector('[data-lst-layout-filter=situacao]').click();
 assert.deepEqual([...d.querySelectorAll('[data-lst-layout-box=situacao] label')].map(l=>[l.textContent,l.querySelector('input').value,l.querySelector('input').checked]),
  [['Sem vínculo','sem_vinculo',false],['Vinculado','vinculado',false],['Anúncio desativado','anuncio_desativado',false],['Produto não encontrado','produto_nao_encontrado',true],['Nada a vincular','nada_a_vincular',true]]);
 d.body.click();
 assert.doesNotMatch(tela(),/sem produto/i);
 // O Excel leva a Situação e, ao lado, o Motivo (os dois novos também).
 d.querySelector('[data-lst-excel]').click();await settle(10);
 assert.deepEqual(e.lists().at(-1).params,{situacao:'produto_nao_encontrado,nada_a_vincular',estoque_de_venda:'1',todas:'1'});
 const xml=Buffer.from(w.__planilha.bytes).toString('utf8'),data=xml.slice(xml.lastIndexOf('<sheetData>'),xml.lastIndexOf('</sheetData>'));
 const rows=[...data.matchAll(/<row r="\d+">(.*?)<\/row>/g)].map(m=>[...m[1].matchAll(/<t xml:space="preserve">(.*?)<\/t>|<v>(.*?)<\/v>/g)].map(x=>x[1]??Number(x[2])));
 assert.equal(rows[0].at(-1),'Motivo');
 // As células vazias não vão ao arquivo: a Situação (e o Motivo, quando tem) são o fim da linha.
 const situ=r=>[r[2],...r.slice(r.findIndex(v=>['Produto não encontrado','Nada a vincular'].includes(v)))];
 assert.deepEqual(rows.slice(1).map(situ),[['B0EXCLUIDO','Produto não encontrado'],['b043-12-20','Nada a vincular','Anúncio não publicado na Magalu'],
  ['MLB8002','Nada a vincular','Anúncio sem código na loja'],['MLB8001','Nada a vincular','Anúncio encerrado na loja'],['9002','Produto não encontrado']]);
 // Vincular à mão o da Magalu: a linha muda na hora e a mensagem diz, com o nome novo, quando entra na lista.
 e.cell('b043-12-20','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.type(pop().querySelector('[data-lst-vinc-q]'),'dg088.ci');await wait(300);await settle();
 e.change(pop().querySelector('[data-lst-vinc-item="p-dg088"]'),true);await settle(10);
 assert.deepEqual(e.situacao('b043-12-20'),['Vinculado',null]);assert.equal(e.cell('b043-12-20','Situação').title,'Vinculado');
 assert.match(e.notice(),/^Vinculado a dg088\.ci \(manual\)\. .*O anúncio só entra na lista na próxima leitura da cópia do DaVinci \(em até 1 hora\); até lá continua contado fora da lista\.$/);
 assert.doesNotMatch(e.notice(),/sem produto/i);
 // "Voltar à lista": a Situação como abre, sem nada ao ERP, e a linha de volta.
 so().querySelector('[data-lst-fora-voltar]').click();await settle();
 assert.deepEqual(e.last(),{estoque_de_venda:'1',offset:'0',limit:'100'});
 assert.equal(count(),'9 anúncios');assert.equal(so(),null);
 assert.equal(fora().textContent,'2 anúncios com produto não encontrado e 3 anúncios sem nada a vincular estão fora da lista · Mostrar');
 // Do começo ao fim, as chaves de antes nunca foram ao ERP.
 assert.ok(e.lists().every(c=>!/sem_produto|avulso/.test(String(c.params.situacao??''))));
});

// Revisão de 30/11 (3ª leva) — o motivo vai escrito na célula como texto: o que vier do ERP nunca vira HTML.
test('Situação 30/11: the motivo written in the cell is plain text, whatever the ERP sends',async()=>{
 const e=await setup({situacoes:true}),d=e.d,motivo='<img src=x onerror="window.__xss=1"> & "aspas"';
 e.f.rows.push(linha('i-ml-atlas',{anuncio:'MLB8009',nome_anuncio:'Motivo estranho',sku_anuncio:'q.ci',situacao:'Nada a vincular',motivo}),
  linha('i-ml-atlas',{anuncio:'MLB8010',nome_anuncio:'Sem motivo',sku_anuncio:'r.ci',situacao:'Nada a vincular'}));
 await e.listings();
 d.querySelector('[data-lst-fora-mostrar]').click();await settle();
 assert.deepEqual(e.situacao('MLB8009'),['Nada a vincular',motivo]);
 assert.equal(e.cell('MLB8009','Situação').title,`${motivo}.`);
 assert.equal(d.querySelectorAll('table.lst-grid img').length,0);assert.equal(e.w.__xss,undefined);
 // Sem motivo, a célula é a de qualquer Situação.
 assert.deepEqual(e.situacao('MLB8010'),['Nada a vincular',null]);assert.ok(!e.cell('MLB8010','Situação').classList.contains('lst-motivo'));
 assert.deepEqual(e.situacao('MLB8001'),['Nada a vincular','Anúncio encerrado na loja']);
});

// Revisão de 30/11 (3ª leva) — a Situação da cópia é lida antes de a rota responder: a busca só enxerga a
// página que está na tela, e a pessoa pode trocar de página enquanto o desfazer está a caminho. Sem isso a
// linha ficava com o "Sem vínculo" da rota até a cópia nova, em vez do "Avulso" que o ERP dava (desde a M-812,
// "Anúncio desativado").
test('Situação 30/11: an undo answered while another page is on screen still gives the row the Situação of the copy',async()=>{
 const e=await setup({filler:150}),d=e.d;
 e.f.rows.push(linha('i-ml-atlas',{anuncio:'MLBAV',nome_anuncio:'A avulso',sku_anuncio:'xx7',situacao:'Anúncio desativado',estoque_anuncio:5}));
 await e.listings();
 const pop=()=>d.querySelector('[data-lst-pop=vincular]');
 e.cell('MLBAV','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.type(pop().querySelector('[data-lst-vinc-q]'),'dg088.ci');await wait(300);await settle();
 e.change(pop().querySelector('[data-lst-vinc-item="p-dg088"]'),true);await settle(10);
 assert.equal(e.text('MLBAV','Situação'),'Vinculado');
 // A rota do desfazer fica presa; nesse meio a pessoa vai para a página 2.
 const handle=e.f.handle;let soltar;const presa=new Promise(r=>{soltar=r;});
 e.f.handle=async(url,options)=>{const r=await handle(url,options);if(String(url).includes('/desfazer'))await presa;return r;};
 e.f.desfazerResp={acao:'apagado',vinculo:null,situacao:'Sem vínculo',desfeito_a_mao:false,envio:null,estoque_no_anuncio:512,aviso:null,avisos:[]};
 e.cell('MLBAV','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.change(pop().querySelector('[data-lst-vinc-item="p-dg088"]'),false);await settle(2);
 assert.equal(e.posts('/api/vinculos/manual/desfazer').length,1);
 d.querySelector('[data-lst-page="1"]').click();await settle();
 assert.equal(e.last().offset,'100');assert.equal(e.row('MLBAV'),null,'a linha não está na página 2');
 soltar();await settle(10);
 assert.equal(e.notice(),'Vínculo desfeito.');
 d.querySelector('[data-lst-page="-1"]').click();await settle();
 assert.equal(e.text('MLBAV','Situação'),'Anúncio desativado');assert.equal(e.text('MLBAV','Código do produto'),'Vincular');
});

// M-238 (02/12/2026, Prévia 68): dentro do DaVinci (o navigation.js põe o <html data-tema> da pessoa; aqui,
// à mão) a lista do Anúncios fica no padrão das tabelas do DaVinci: vai até a moldura, sem linha vertical,
// cabeçalho na cor do cabeçalho (no Azul, rgb(229,231,235), o exemplo do pedido) com letra preta 11px/700,
// a linha com o mouse inteira nessa cor, os códigos na letra do sistema e o motivo embaixo da Situação em
// 12px/400 e na letra das células, rgb(15,23,41) (fora, o cinza de antes). O /erp aberto sozinho (sem
// data-tema) fica como antes. O mouse não existe no jsdom: a regra é conferida pelo seletor (sem o :hover).
test('M-238: inside DaVinci the Anúncios list reaches the frame, has no vertical line, the header and the hovered row in the theme header colour, codes in the system font and the motivo in 12px; the /erp alone stays the same',async()=>{
 const e=await setup({situacoes:true}),d=e.d,w=e.w;await e.listings();
 d.querySelector('[data-lst-fora-mostrar]').click();await settle();
 const st=d.createElement('style');st.textContent=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');d.head.append(st);
 const css=el=>w.getComputedStyle(el),table=()=>d.querySelector('table.lst-grid'),ths=()=>[...d.querySelectorAll('table.lst-grid thead th')];
 const regra=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8').match(/\n(:root\[data-tema\] :is\([^)]*\)>tbody>tr[^{]*:hover[^{]*)\{background-color:var\(--tema-cabecalho\)\}/)[1];
 const mouse=regra.replace(':hover','');
 const [anuncio,motivo]=FORA_DA_LISTA[0],linha=()=>e.row(anuncio);
 const px=table().style.minWidth;assert.match(px,/^\d+px$/);assert.equal(table().style.width,px);
 // Fora do DaVinci: a largura exata, a linha vertical, o cabeçalho cinza-claro 600, a letra de máquina, o motivo 11px.
 assert.equal(css(table()).minWidth,px);
 assert.deepEqual([css(ths()[1]).borderLeftWidth,css(ths()[1]).backgroundColor,css(ths()[1]).fontWeight],['1px','rgb(243, 244, 246)','600']);
 assert.equal(css(e.cell(anuncio,'Conta')).borderLeftWidth,'1px');
 assert.match(css(e.cell(anuncio,'Anúncio')).fontFamily,/^ui-monospace/);
 const motivoFora=css(e.cell(anuncio,'Situação').querySelector('[data-lst-motivo]'));assert.deepEqual([motivoFora.fontSize,motivoFora.color],['11px','rgb(107, 114, 128)']);
 assert.equal(linha().children[0].matches(mouse),false,'sem o tema a linha não muda com o mouse');
 // Dentro do DaVinci, no Azul.
 d.documentElement.setAttribute('data-tema','azul');
 assert.equal(css(d.documentElement).getPropertyValue('--tema-cabecalho').trim(),'rgb(229,231,235)');
 assert.equal(css(table()).minWidth,'100%','até a moldura (a soma das colunas continua no width)');assert.equal(table().style.minWidth,px);
 for(const th of ths()){const c=css(th);assert.deepEqual([c.backgroundColor,c.color,c.fontSize,c.fontWeight,c.whiteSpace,c.borderLeftWidth],['var(--tema-cabecalho)','var(--tema-cabecalho-texto)','11px','700','normal','0px'],th.textContent);}
 for(const td of linha().children){const c=css(td);assert.equal(c.borderLeftWidth,'0px');assert.equal(c.backgroundColor,'rgb(255, 255, 255)');assert.equal(c.fontSize,'12px');}
 const sistema=css(table()).fontFamily;assert.match(sistema,/^ui-sans-serif, system-ui/);
 assert.equal(css(e.cell(anuncio,'Anúncio')).fontFamily,sistema);assert.equal(css(e.cell(anuncio,'Código do anúncio')).fontFamily,sistema);
 const marca=css(e.cell(anuncio,'Situação').querySelector('[data-lst-motivo]'));assert.deepEqual([marca.fontSize,marca.fontWeight,marca.lineHeight,marca.color],['12px','400','16px','rgb(15, 23, 41)'],'a 2ª linha como a 1ª, também na cor');
 assert.equal(e.cell(anuncio,'Situação').querySelector('[data-lst-motivo]').textContent,motivo);
 // Alinhamento de antes: no centro, os nomes à esquerda.
 assert.equal(css(e.cell(anuncio,'Conta')).textAlign,'center');
 // A linha com o mouse: inteira; a célula aberta (o menu da linha) não muda.
 assert.ok([...linha().children].every(td=>td.matches(mouse)),'a linha inteira');
 const aberta=d.createElement('td');aberta.className='is-open';linha().append(aberta);assert.equal(aberta.matches(mouse),false,'a célula aberta fica');aberta.remove();
 // A de "nenhum anúncio" fica de fora.
 d.querySelector('[data-lst-menu=plataforma]').click();d.querySelector('[data-lst-none=plataforma]').click();await settle();
 const vazia=d.querySelector('table.lst-grid tbody td');assert.ok(vazia.classList.contains('empty'));assert.equal(vazia.matches(mouse),false);
 // Uma moldura de 0,75px e raio de 4px.
 const m=css(d.querySelector('[data-lst-frame]'));assert.deepEqual([m.borderTopWidth,m.borderTopColor,m.borderRadius],['0.75px','rgb(229, 231, 235)','4px']);
});

// ─── M-274 (03/12/2026): "Código do anúncio" / "Código do produto", o "Filtrar" deles e Enter no Vincular ───
const deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r;});return {promise,resolve};};
async function codBox(e,col){
 const d=e.d;if(!d.querySelector('[data-lst-menu-box=layout]'))d.querySelector('[data-lst-menu=layout]').click();
 if(!d.querySelector(`[data-lst-layout-box=${col}]`))d.querySelector(`[data-lst-layout-filter=${col}]`).click();
 await settle(10);return d.querySelector(`[data-lst-layout-box=${col}]`);
}
const codCalls=e=>e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios/codigos');
const codLabels=box=>[...box.querySelectorAll('[data-lst-cod-list] label')].map(l=>[l.textContent,l.querySelector('input').checked]);
const codFoot=box=>box.querySelector('[data-lst-cod-foot]');
const codOpt=(e,key,v)=>e.d.querySelector(`[data-lst-cod="${key}"][value="${v}"]`);
// As cores da tela: o style.css e o bling-layout.css de verdade.
const comCss=e=>{const st=e.d.createElement('style');st.textContent=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');e.d.head.append(st);};

test('M-274 item 1: "Código do anúncio" e "Código do produto" no cabeçalho, no Layout, no Excel e no Vincular; as chaves e a busca da barra não mudam',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 assert.deepEqual(e.headers(),['Plataforma','Conta','Anúncio','Anúncio variação','Código do anúncio','Código do produto','Estoque anúncio','Estoque produto','Situação']);
 assert.deepEqual([...d.querySelectorAll('table.lst-grid thead th[data-column]')].slice(4,6).map(th=>th.dataset.column),['sku_anuncio','sku_produto']);
 assert.equal(d.querySelector('#anuncios-bar [name=query]').placeholder,'Buscar por SKU ou descrição...');
 assert.equal(e.text('111','Código do produto'),'x1.ci · SKU diferente');
 e.cell('dg088-ci-a001-ci','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 const pop=d.querySelector('[data-lst-pop]');
 assert.equal(pop.querySelector('[data-lst-vinc-anuncio]').textContent,'Anúncio dg088-ci-a001-ci · Código no anúncio: dg088.ci.a001.ci');
 assert.equal(pop.querySelector('[data-lst-vinc-sugestao]').textContent,'Sugestão: dg088.ci+a001.ci tem o mesmo código do anúncio, só muda a pontuação.');
 assert.equal(pop.querySelector('[data-lst-vinc-q]').placeholder,'Buscar por SKU ou descrição...');
});

test('M-274 itens 2–4: a caixa do Filtrar como a do Produto modelo — busca, Marcar todas · Limpar, "(em branco)" em primeiro e o rodapé',async()=>{
 const e=await setup({filler:60}),d=e.d;await e.listings();
 const box=await codBox(e,'sku_anuncio');
 const call=codCalls(e).at(-1).params;assert.deepEqual([call.coluna,call.q,call.limite],['anuncio','','50']);
 // Mesma ordem da caixa do Produto modelo: a busca, os dois botões, a lista e (aqui) o rodapé.
 const g=box.querySelector('[data-lst-layout-group=codigo_anuncio]');
 assert.deepEqual([...g.children].map(c=>c.matches('label.p2-layout-busca')?'busca':c.matches('.catalog-bar-menu-head')?'botoes':c.matches('.p2-layout-values')?'lista':c.matches('[data-lst-cod-foot]')?'rodape':'?'),['busca','botoes','lista','rodape']);
 const q=box.querySelector('[data-lst-cod-q]');assert.deepEqual([q.placeholder,q.getAttribute('aria-label')],['Buscar código…','Buscar código']);
 assert.deepEqual([...g.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 const labels=codLabels(box);
 assert.deepEqual(labels[0],['(em branco)',true],'(em branco) em primeiro');
 assert.equal(labels.length,51,'(em branco) e 50 códigos');
 assert.deepEqual(labels.slice(1).map(l=>l[0]),e.f.codigos(new URLSearchParams({coluna:'anuncio',q:'',limite:'50'})).itens,'na ordem do servidor');
 assert.equal(codFoot(box).textContent,'Mostrando 50 de 67 códigos. Digite para achar outro.');
 assert.ok(!codFoot(box).classList.contains('is-erro'));
 // Buscar: espera 250 ms; "(em branco)" some; as marcas não mudam.
 e.type(q,'f1');await settle();assert.equal(codCalls(e).length,1,'espera a digitação');
 await wait(300);await settle(10);
 const b2=d.querySelector('[data-lst-layout-box=sku_anuncio]');
 assert.equal(codCalls(e).at(-1).params.q,'f1');
 assert.deepEqual(codLabels(b2).map(l=>l[0]),['f1','f10','f11','f12','f13','f14','f15','f16','f17','f18','f19']);
 assert.equal(codFoot(b2).textContent,'11 códigos com "f1".');
 assert.equal(d.activeElement,b2.querySelector('[data-lst-cod-q]'),'o foco fica na busca');assert.equal(b2.querySelector('[data-lst-cod-q]').value,'f1');
 e.type(b2.querySelector('[data-lst-cod-q]'),'f59');await wait(300);await settle(10);
 assert.equal(codFoot(d.querySelector('[data-lst-layout-box=sku_anuncio]')).textContent,'1 código com "f59".');
 e.type(d.querySelector('[data-lst-cod-q]'),'zzz');await wait(300);await settle(10);
 assert.equal(codFoot(d.querySelector('[data-lst-layout-box=sku_anuncio]')).textContent,'Nenhum código com "zzz".');
 e.type(d.querySelector('[data-lst-cod-q]'),'f');await wait(300);await settle(10);
 assert.equal(codFoot(d.querySelector('[data-lst-layout-box=sku_anuncio]')).textContent,'Mostrando 50 de 60 códigos com "f".');
 // Resposta antiga não vale: a de "dg" chega depois da de "a01".
 const hold=deferred();e.f.holdCodigos=hold.promise;
 e.type(d.querySelector('[data-lst-cod-q]'),'dg');await wait(300);await settle();
 e.type(d.querySelector('[data-lst-cod-q]'),'a01');await wait(300);await settle(10);
 hold.resolve();await settle(10);
 assert.deepEqual(codLabels(d.querySelector('[data-lst-layout-box=sku_anuncio]')).map(l=>l[0]),['a015']);
 assert.equal(e.lists().every(c=>!('codigo_anuncio_modo' in c.params)),true,'buscar não liga o filtro');
 // Fechar e abrir de novo: a busca volta vazia e a lista é relida.
 d.querySelector('[data-lst-layout-filter=sku_anuncio]').click();await settle();
 assert.equal(d.querySelector('[data-lst-layout-box=sku_anuncio]'),null);
 const n=codCalls(e).length;d.querySelector('[data-lst-layout-filter=sku_anuncio]').click();await settle(10);
 assert.equal(codCalls(e).length,n+1);assert.equal(codCalls(e).at(-1).params.q,'');assert.equal(d.querySelector('[data-lst-cod-q]').value,'');
});

test('M-274 itens 5–6: menos / só, Marcar todas e Limpar com e sem busca, "Filtro ligado", Layout aceso, (E) com os outros filtros e o Excel',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.listings();
 const box=()=>d.querySelector('[data-lst-layout-box=sku_produto]');
 await codBox(e,'sku_produto');
 assert.deepEqual(codLabels(box()).map(l=>l[0]),['(em branco)','a015','dg088.ci','dg088.ci+a001.ci','x1.ci']);
 assert.equal(codFoot(box()).textContent,'4 códigos.');
 const link=()=>d.querySelector('[data-lst-layout-filter=sku_produto]'),aceso=()=>d.querySelector('[data-lst-menu=layout]').classList.contains('is-filtered');
 assert.deepEqual([link().textContent,aceso()],['Filtrar',false]);
 // Desmarcar "(em branco)": menos, só ele.
 e.change(codOpt(e,'codigo_produto','__branco__'),false);await settle(10);
 assert.deepEqual([e.last().codigo_produto_modo,e.last().codigo_produto],['menos','__branco__']);
 assert.deepEqual(e.anuncios().sort(),['111','22499563693','B0FW5VDY42','MLB5556040565'].sort());
 assert.deepEqual([link().textContent,aceso()],['Filtro ligado',true]);
 assert.equal(d.activeElement,codOpt(e,'codigo_produto','__branco__'),'o foco fica na caixinha');
 assert.ok(box(),'a caixa continua aberta');
 // (E) com a Plataforma.
 d.querySelector('[data-lst-menu=plataforma]').click();d.querySelector('[data-lst-none=plataforma]').click();e.change(e.option('plataforma','shopee'),true);await settle(10);
 assert.deepEqual([e.last().plataforma,e.last().codigo_produto_modo],['shopee','menos']);
 assert.deepEqual(e.anuncios().sort(),['111','22499563693']);
 d.querySelector('[data-lst-all=plataforma]').click();await settle(10);
 // Limpar sem busca: só, vazio — nenhuma linha, sem perguntar ao ERP.
 await codBox(e,'sku_produto');
 const n=e.lists().length;
 box().querySelector('[data-lst-none=codigo_produto]').click();await settle(10);
 assert.equal(e.lists().length,n,'nada vai ao ERP');
 assert.deepEqual(e.anuncios(),[]);assert.equal(d.querySelector('table.lst-grid tbody td.empty').textContent,'Nenhum anúncio nesta seleção.');
 assert.ok(codLabels(box()).every(l=>!l[1]),'tudo desmarcado');
 // Marcar um: só ele.
 e.change(codOpt(e,'codigo_produto','dg088.ci'),true);await settle(10);
 assert.deepEqual([e.last().codigo_produto_modo,e.last().codigo_produto],['so','dg088.ci']);
 assert.deepEqual(e.anuncios(),['22499563693']);
 // Excel leva o filtro.
 w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};
 d.querySelector('[data-lst-excel]').click();await settle(10);
 const xl=e.lists().at(-1).params;assert.deepEqual([xl.todas,xl.codigo_produto_modo,xl.codigo_produto],['1','so','dg088.ci']);
 // Com busca, Marcar todas / Limpar só valem para os da caixa.
 await codBox(e,'sku_produto');
 e.type(box().querySelector('[data-lst-cod-q]'),'dg088');await wait(300);await settle(10);
 assert.deepEqual(codLabels(box()),[['dg088.ci',true],['dg088.ci+a001.ci',false]]);
 box().querySelector('[data-lst-all=codigo_produto]').click();await settle(10);
 assert.deepEqual([e.last().codigo_produto_modo,e.last().codigo_produto.split('\n').sort()],['so',['dg088.ci','dg088.ci+a001.ci']]);
 const m=e.lists().length;box().querySelector('[data-lst-none=codigo_produto]').click();await settle(10);
 assert.equal(e.anuncios().length,0);assert.equal(e.lists().length,m,'só, vazio: nenhuma linha, sem perguntar ao ERP');
 assert.deepEqual(codLabels(box()),[['dg088.ci',false],['dg088.ci+a001.ci',false]]);
 // Sem busca, Marcar todas: o começo (sem filtro, nada a mais vai ao ERP).
 e.type(box().querySelector('[data-lst-cod-q]'),'');await wait(300);await settle(10);
 box().querySelector('[data-lst-all=codigo_produto]').click();await settle(10);
 assert.equal('codigo_produto_modo' in e.last(),false);assert.equal('codigo_produto' in e.last(),false);
 assert.deepEqual([link().textContent,aceso()],['Filtrar',false]);
 assert.ok(codLabels(box()).every(l=>l[1]));
 // Os dois juntos (E): o Código do anúncio também.
 await codBox(e,'sku_anuncio');
 e.change(codOpt(e,'codigo_anuncio','a015'),false);await settle(10);
 assert.deepEqual([e.last().codigo_anuncio_modo,e.last().codigo_anuncio],['menos','a015']);
 assert.ok(!e.anuncios().includes('B0FW5VDY42'));
});

test('M-274 item 5: mais de 4.000 letras não entra — a caixinha volta e o rodapé diz em vermelho; digitar apaga',async()=>{
 const e=await setup({longos:60}),d=e.d;comCss(e);await e.listings();
 const box=()=>d.querySelector('[data-lst-layout-box=sku_anuncio]');
 await codBox(e,'sku_anuncio');
 e.type(box().querySelector('[data-lst-cod-q]'),'xxx');await wait(300);await settle(10);
 assert.equal(codLabels(box()).length,50);
 const n=e.lists().length;
 box().querySelector('[data-lst-none=codigo_anuncio]').click();await settle(10);
 assert.equal(e.lists().length,n,'nada mudou');
 assert.equal(codFoot(box()).textContent,'Códigos demais neste filtro. Nada mudou.');
 assert.ok(codFoot(box()).classList.contains('is-erro'));
 assert.equal(e.w.getComputedStyle(codFoot(box())).color,'rgb(185, 28, 28)');
 assert.ok(codLabels(box()).every(l=>l[1]),'as marcas ficam');
 assert.equal(d.querySelector('[data-lst-layout-filter=sku_anuncio]').textContent,'Filtrar');
 // Códigos de 91 letras: 43 cabem (3.955 com as quebras de linha); o 44º passaria (4.047).
 for(let i=0;i<43;i++){e.change(box().querySelectorAll('[data-lst-cod]')[i],false);await settle(4);}
 assert.equal(e.last().codigo_anuncio.split('\n').length,43);assert.equal(e.last().codigo_anuncio.length,3955);
 const passa=box().querySelectorAll('[data-lst-cod]')[43];
 e.change(passa,false);await settle(10);
 assert.equal(passa.checked,true,'a caixinha volta');assert.equal(e.last().codigo_anuncio.split('\n').length,43);
 assert.equal(codFoot(box()).textContent,'Códigos demais neste filtro. Nada mudou.');
 e.type(box().querySelector('[data-lst-cod-q]'),'xxxx');
 assert.ok(!codFoot(box()).classList.contains('is-erro'),'digitar apaga o vermelho');
});

test('M-274 itens 3–4: falha ao ler os códigos e o redesenho não perde a rolagem da lista',async()=>{
 const e=await setup({filler:60}),d=e.d;await e.listings();
 e.f.codigosFalha='A cópia do DaVinci ainda está sendo lida.';
 const box=await codBox(e,'sku_anuncio');
 assert.equal(codFoot(box).textContent,'A cópia do DaVinci ainda está sendo lida.');
 assert.deepEqual(codLabels(box),[['(em branco)',true]]);
 e.f.codigosFalha=null;
 e.type(box.querySelector('[data-lst-cod-q]'),'f');await wait(300);await settle(10);
 const lista=()=>d.querySelector('[data-lst-cod-list=codigo_anuncio]');
 assert.equal(codLabels(d.querySelector('[data-lst-layout-box=sku_anuncio]')).length,50);
 lista().scrollTop=120;
 e.change(codOpt(e,'codigo_anuncio','f10'),false);await settle(10);
 assert.equal(lista().scrollTop,120,'a rolagem fica');assert.equal(d.activeElement,codOpt(e,'codigo_anuncio','f10'));
 assert.equal(d.querySelector('[data-lst-cod-q]').value,'f','o texto fica');
});

test('M-274 itens 7–8: Enter no Vincular — código inteiro vincula; parcial, inativo, excluído e sem cópia não gravam e o rodapé fica vermelho até digitar',async()=>{
 const e=await setup(),d=e.d;comCss(e);await e.listings();
 const exatos=()=>e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios/produtos'&&c.params.exato==='1');
 const buscas=q=>e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios/produtos'&&c.params.exato!=='1'&&c.params.q===q);
 const pop=()=>d.querySelector('[data-lst-pop=vincular]'),search=()=>pop().querySelector('[data-lst-vinc-q]'),foot=()=>pop().querySelector('[data-lst-vinc-foot]');
 const open=async anuncio=>{e.cell(anuncio,'Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);};
 // Parcial: não grava; vermelho; foco na busca; a lista segue o texto (uma busca só: o Enter cancelou a espera).
 await open('MLB777');
 e.type(search(),'dg08');e.key(search(),'Enter');await settle(10);
 assert.deepEqual([exatos().length,exatos()[0].params.q,exatos()[0].params.chave_id],[1,'dg08',e.f.key('MLB777')]);
 assert.equal(foot().textContent,'Código não cadastrado na tabela de produtos. Nada foi gravado.');
 assert.ok(foot().classList.contains('is-erro'));assert.equal(e.w.getComputedStyle(foot()).color,'rgb(185, 28, 28)');
 assert.equal(d.activeElement,search());
 await wait(300);await settle(10);
 assert.equal(buscas('dg08').length,1,'a lista segue o texto, uma vez');
 assert.ok([...pop().querySelectorAll('.lst-pop-sku')].some(s=>s.textContent==='dg088.ci'));
 assert.equal(foot().textContent,'Código não cadastrado na tabela de produtos. Nada foi gravado.','continua vermelho');
 assert.equal(e.posts('/api/vinculos/manual').length,0);
 // Digitar apaga o vermelho.
 e.type(search(),'dg08x');assert.ok(!foot().classList.contains('is-erro'));
 // Inativo, excluído e sem cópia.
 for(const [code,motivo,texto] of [['dg999.ci','inativo','Este código está inativo na tabela de produtos. Nada foi gravado.'],['velho.sp','excluido','Código não cadastrado na tabela de produtos. Nada foi gravado.'],['novo.ci','sem_copia','Este código ainda não chegou à cópia do DaVinci. Nada foi gravado.']]){
  e.f.motivos[code]=motivo;e.type(search(),code);e.key(search(),'Enter');await settle(10);
  assert.equal(foot().textContent,texto,motivo);
 }
 assert.equal(e.posts('/api/vinculos/manual').length,0);
 // Vazio: nada.
 const antes=exatos().length;e.type(search(),'   ');e.key(search(),'Enter');await settle(10);assert.equal(exatos().length,antes);
 // Código inteiro (maiúscula e espaço nas pontas não contam): vincula como se marcasse.
 e.type(search(),'  DG088.CI ');e.key(search(),'Enter');await settle(10);
 assert.equal(pop(),null,'o menu fecha');
 await until(()=>e.posts('/api/vinculos/manual').length===1,'vínculo');await settle(10);
 assert.equal(e.posts('/api/vinculos/manual')[0].body.product_id,'p-dg088');
 assert.equal(e.text('MLB777','Código do produto'),'dg088.ci · manual');
 assert.match(e.notice(),/^Vinculado a dg088\.ci \(manual\)\./);
});

test('M-274 itens 7–8: Enter — já vinculado só fecha, sem digitar só a sugestão, e a resposta não vale com o menu fechado, o texto mudado ou em composição',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const exatos=()=>e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios/produtos'&&c.params.exato==='1');
 const pop=()=>d.querySelector('[data-lst-pop=vincular]'),search=()=>pop().querySelector('[data-lst-vinc-q]');
 const open=async anuncio=>{e.cell(anuncio,'Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);};
 // Já é o da linha: só fecha, sem gravar; o foco volta à célula.
 await open('22499563693');
 e.type(search(),'dg088.ci');e.key(search(),'Enter');await settle(10);
 assert.equal(pop(),null);assert.equal(e.posts('/api/vinculos/manual').length+e.posts('/api/vinculos/manual/desfazer').length,0);
 assert.equal(d.activeElement,e.cell('22499563693','Código do produto').querySelector('[data-lst-vincular]'));
 // Sem digitar, sem sugestão: nada (a busca veio preenchida com o pedaço do código do anúncio).
 await open('MLB777');assert.equal(search().value,'old');
 const ja=exatos().length;e.key(search(),'Enter');await settle(10);assert.equal(exatos().length,ja);assert.ok(pop());
 // Sem digitar, com sugestão: vincula a sugestão.
 await open('dg088-ci-a001-ci');assert.equal(search().value,'dg088.ci+a001.ci');
 e.key(search(),'Enter');await settle(10);
 await until(()=>e.posts('/api/vinculos/manual').length===1,'sugestão');assert.equal(e.posts('/api/vinculos/manual')[0].body.product_id,'p-kit');
 await settle(10);
 // Menu fechado antes da resposta: não grava.
 await open('MLB777');let hold=deferred();e.f.holdExato=hold.promise;
 e.type(search(),'dg088.ci');e.key(search(),'Enter');await settle();
 e.key(search(),'Escape');hold.resolve();await settle(10);
 assert.equal(e.posts('/api/vinculos/manual').length,1,'nada a mais');
 // Texto mudado antes da resposta: não vale (nem o vermelho).
 await open('MLB777');hold=deferred();e.f.holdExato=hold.promise;
 e.type(search(),'dg08');e.key(search(),'Enter');await settle();
 e.type(search(),'dg088');hold.resolve();await settle(10);
 assert.ok(!pop().querySelector('[data-lst-vinc-foot]').classList.contains('is-erro'));
 assert.notEqual(pop().querySelector('[data-lst-vinc-foot]').textContent,'Código não cadastrado na tabela de produtos. Nada foi gravado.');
 // Em composição (IME): o Enter não vale.
 const n=exatos().length;e.type(search(),'dg088.ci');
 search().dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true}));await settle(10);
 assert.equal(exatos().length,n);assert.ok(pop());
 // Falha do ERP: a mensagem de hoje, sem gravar.
 e.f.exatoFalha='Não foi possível ler os produtos.';
 e.key(search(),'Enter');await settle(10);
 assert.equal(pop().querySelector('[data-lst-vinc-foot]').textContent,'Não foi possível ler os produtos.');
 assert.equal(e.posts('/api/vinculos/manual').length,1);
});

// M-359 (03/12/2026): Código do produto e Estoque produto pelo número. Os exemplos do pedido (busca dg054).
const TAGS=['.sp','.cd','.ra','.ci','.pi','.dv'],POR={por_numero:'1',tags_envio:'.cd,.ci,.dv,.pi,.ra,.sp'};
const prod=(sku,available,extra={})=>({sku,name:`Produto ${sku}`,kind:'simple',components:[],balances:[{depot:'geral',physical:available===null?null:String(available),reserved:'0',available:available===null?null:String(available)}],...extra});
const prodKit=(sku,available)=>prod(sku,available,{kind:'kit',components:[{sku:'a001.sp',quantity:'1'}]});
function numeroDados(){
 return {
  products:[prod('dg054.ci',118),prod('DG054.SP',100),prod('dg054.ra',52,{details:{status:'inactive'}}),prod('dg054.pi',999,{details:{status:'deleted'}}),
   prodKit('dg054.sp+a001.sp',150),prodKit('dg054.ci+a001.ra',120),prod('b025.12',9),prod('z2827.us',1),prod('x100.ci',null),prod('x100.sp',3),prod('dg088.ci',1182),prod('dg088.sp',18)],
  rows:[
   linha('i-am-kfa',{anuncio:'B0GXCF869N',external_id:'dg054.sp',chave_var:'B0GXCF869N',nome_anuncio:'Celular DG054',sku_anuncio:'dg054.sp',produto_id:'p-dg054',produto_sku:'dg054.ci',produto_nome:'DG054',estoque_anuncio:118,last_sync_status:'ok',estoque_produto:118,link_id:'N1',sku_diferente:true}),
   linha('i-ml-atlas',{anuncio:'MLB7991021066',nome_anuncio:'Kit DG054',sku_anuncio:'dg054.sp+a001.sp',produto_id:'p-k',produto_sku:'dg054.sp+a001.sp',estoque_anuncio:257,last_sync_status:'skipped',estoque_produto:150,link_id:'N2'}),
   linha('i-ml-atlas',{anuncio:'MLB3',nome_anuncio:'Mala',sku_anuncio:'b025.13',produto_id:'p-b',produto_sku:'b025.12',estoque_anuncio:9,estoque_produto:9,link_id:'N3',sku_diferente:true}),
   linha('i-ml-atlas',{anuncio:'MLB4',nome_anuncio:'Manual',sku_anuncio:'zz9',produto_id:'p-us',produto_sku:'z2827.us',estoque_anuncio:1,estoque_produto:1,link_id:'N4',origem:'manual'}),
   linha('i-ml-atlas',{anuncio:'MLB5',nome_anuncio:'Saldo desconhecido',sku_anuncio:'x100.sp',produto_id:'p-x',produto_sku:'x100.sp',estoque_anuncio:3,estoque_produto:3,link_id:'N5'}),
   linha('i-sh-barbosa',{anuncio:'9100',variacao:'1',nome_anuncio:'Solto',sku_anuncio:'dg088.sp',estoque_anuncio:7}),
  ]};
}
const codigo=(e,a)=>{const td=e.cell(a,'Código do produto');return [td.textContent,td.title];};
const listas=e=>e.f.calls.filter(c=>c.path==='/api/produto-cadastros/listas').length;

test('M-359: the list asks by number and shows it — dg054, the code in the tip, the sum of every tag and "SKU diferente" only when the number changes',async()=>{
 const e=await setup({...numeroDados(),tags:TAGS}),d=e.d;await settle();const lidas=listas(e);await e.listings();
 assert.deepEqual(e.last(),{...POR,estoque_de_venda:'1',offset:'0',limit:'100'});
 assert.equal(e.lists().length,1,'um pedido só');assert.equal(listas(e),lidas,'com as tags na mão, nenhuma leitura a mais');
 assert.deepEqual(codigo(e,'B0GXCF869N'),['dg054','dg054.ci']);assert.equal(e.text('B0GXCF869N','Estoque produto'),'270');
 assert.equal(e.text('B0GXCF869N','Estoque anúncio'),'118');assert.equal(e.text('B0GXCF869N','Código do anúncio'),'dg054.sp');
 assert.deepEqual(codigo(e,'MLB7991021066'),['dg054+a001','dg054.sp+a001.sp']);assert.equal(e.text('MLB7991021066','Estoque produto'),'270','só os kits');
 assert.equal(e.text('MLB7991021066','Estoque anúncio'),'257 · sem envio');
 assert.deepEqual(codigo(e,'MLB3'),['b025.12 · SKU diferente','b025.12']);
 assert.deepEqual(codigo(e,'MLB4'),['z2827.us · manual','z2827.us']);
 assert.deepEqual([codigo(e,'MLB5')[0],e.text('MLB5','Estoque produto')],['x100','—'],'um saldo desconhecido deixa a soma vazia');
 assert.deepEqual([codigo(e,'9100')[0],e.text('9100','Estoque produto')],['Vincular','—']);
 // O botão de hoje, o mesmo menu, com os códigos inteiros (item 11).
 const b=e.cell('B0GXCF869N','Código do produto').querySelector('button.lst-open[data-lst-vincular]');assert.equal(b.textContent,'dg054');
 b.click();await settle(10);
 const pop=d.querySelector('[data-lst-pop=vincular]');
 assert.equal(pop.querySelector('[data-lst-vinc-q]').value,'dg054.ci');
 assert.deepEqual([...pop.querySelectorAll('.lst-pop-item')].map(l=>[l.querySelector('.lst-pop-sku').textContent,l.querySelector('input').checked]),[['dg054.ci',true]]);
});

test('M-359: without the tags, or with an ERP that does not answer produto_numero, the tab is the one of before',async()=>{
 const antes=[['dg054.ci · SKU diferente','dg054.ci · SKU diferente'],'118'],ver=e=>[codigo(e,'B0GXCF869N'),e.text('B0GXCF869N','Estoque produto')];
 // Sem resposta do DaVinci: espera uma vez por state e pede sem o número.
 const e=await setup(numeroDados());await e.listings();
 assert.deepEqual(e.last(),{estoque_de_venda:'1',offset:'0',limit:'100'});assert.deepEqual(ver(e),antes);
 const n=listas(e);e.w.__anuTeste.reler();await settle();assert.equal(listas(e),n,'a mesma espera serve para o state inteiro');
 // As tags respondem depois (outro state): a lista passa para o número, com um pedido só de linhas.
 e.f.tags=TAGS;await e.w.__anuTeste.estado();await settle(10);
 assert.deepEqual(e.last(),{...POR,estoque_de_venda:'1',offset:'0',limit:'100'});assert.deepEqual(ver(e),[['dg054','dg054.ci'],'270']);
 // Resposta antiga: o pedido vai com o número, a linha vem sem produto_numero.
 const v=await setup({...numeroDados(),tags:TAGS,antigo:true});await v.listings();
 assert.equal(v.last().por_numero,'1');assert.deepEqual(ver(v),antes);
 v.w.__anuTeste.aoVivo([{sku:'DG054.SP',balances:prod('x',1).balances}]);assert.deepEqual(ver(v),antes,'ao vivo, só o código vinculado');
 // M-710: nem o do próprio código: o Estoque produto é o número do servidor, até a próxima leitura da lista.
 v.w.__anuTeste.aoVivo([{sku:'dg054.ci',balances:prod('x',90).balances}]);assert.equal(ver(v)[1],'118');
 // Nenhuma tag cadastrada: como antes, sem esperar.
 const z=await setup({...numeroDados(),tags:[]});await z.listings();assert.deepEqual(z.last(),{estoque_de_venda:'1',offset:'0',limit:'100'});
});

test('M-359: opening the tab before the tags arrive waits for them (one request of rows), but never more than the limit',async()=>{
 const dados={...numeroDados(),tags:TAGS},hold=deferred(),f2=fake(dados);f2.holdTags=hold.promise;
 const s=await setupCom(f2);s.d.querySelector('[data-products-view=listings]').click();await settle(10);
 assert.equal(s.lists().length,0,'espera as tags');assert.match(s.d.querySelector('table.lst-grid tbody').textContent,/Carregando os anúncios/);
 hold.resolve();await settle(20);
 assert.deepEqual(s.lists().map(c=>c.params),[{...POR,estoque_de_venda:'1',offset:'0',limit:'100'}]);assert.equal(codigo(s,'B0GXCF869N')[0],'dg054');
 // DaVinci mudo: passa o prazo (aqui encurtado) e a lista vem como antes; as tags que chegam depois a refazem.
 const f3=fake(dados),mudo=deferred();f3.holdTags=mudo.promise;
 const m=await setupCom(f3,{prazo:20});m.d.querySelector('[data-products-view=listings]').click();
 await until(()=>m.lists().length===1,'o prazo das tags');await settle(10);
 assert.deepEqual(m.last(),{estoque_de_venda:'1',offset:'0',limit:'100'});assert.equal(codigo(m,'B0GXCF869N')[0],'dg054.ci · SKU diferente');
 mudo.resolve();await settle(20);
 assert.deepEqual(m.last(),{...POR,estoque_de_venda:'1',offset:'0',limit:'100'});assert.equal(codigo(m,'B0GXCF869N')[0],'dg054');
});

// M-710 (10/12/2026): a soma de depois de Vincular e Desfazer é a do servidor (GET /api/erp-local/anuncios/venda); o
// número e a marca continuam os da função única.
test('M-359: after Vincular and undoing, the row has the number and the mark of the single function (product-number.js) and the server sum (M-710)',async()=>{
 const e=await setup({...numeroDados(),tags:TAGS}),d=e.d;await e.listings();
 const vinculo=o=>[200,{acao:'criado',vinculo:{id:'L9',product_id:'p-dg088',stock:7,last_sync_status:'ok',origem:'automatico',produto_sku:'dg088.ci',produto_nome:'DG088',produto_situacao:'A',situacao:'Vinculado',external_sku:'dg088.sp',updated_at:'2026-12-03T13:00:00Z',...o},envio:{status:'ok'},avisos:[]}];
 const vincular=async(a,q,id)=>{e.cell(a,'Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);e.type(d.querySelector('[data-lst-vinc-q]'),q);await wait(300);await settle(10);e.change(d.querySelector(`[data-lst-vinc-item="${id}"]`),true);await settle(10);};
 e.f.vincularResp=vinculo();await vincular('9100','dg088.ci','p-dg088');
 assert.deepEqual([codigo(e,'9100'),e.text('9100','Estoque produto')],[['dg088','dg088.ci'],'1.200'],'dg088.sp × dg088.ci: só a tag muda');
 assert.deepEqual(e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios/venda').at(-1).params,{produto_sku:'dg088.ci',integration_id:'i-sh-barbosa'},'o número do servidor');
 assert.match(e.notice(),/^Vinculado a dg088\.ci\./,'a mensagem diz o código inteiro');
 assert.equal(e.text('B0GXCF869N','Estoque produto'),'270','as outras linhas não mudam');
 // O número é outro: a marca continua.
 e.f.vincularResp=vinculo({external_sku:'b025.13'});await vincular('MLB3','dg088.ci','p-dg088');
 assert.deepEqual(codigo(e,'MLB3'),['dg088 · SKU diferente','dg088.ci']);
 // Manual, como hoje.
 e.f.vincularResp=vinculo({origem:'manual',external_sku:'x100.sp'});await vincular('MLB5','dg088.ci','p-dg088');
 assert.equal(codigo(e,'MLB5')[0],'dg088 · manual');
 // Desfazer: sem número e sem soma.
 e.cell('9100','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.change(d.querySelector('[data-lst-vinc-item="p-dg088"]'),false);await settle(10);
 assert.deepEqual([codigo(e,'9100')[0],e.text('9100','Estoque produto')],['Vincular','—']);
 // Desfazer que volta ao vínculo de antes: de novo o número, a soma e a marca.
 e.f.desfazerResp={acao:'voltou',vinculo:vinculo({product_id:'p-dg054',produto_sku:'dg054.ci',external_sku:'b025.13'})[1].vinculo,situacao:'Vinculado',desfeito_a_mao:false,avisos:[]};
 e.cell('MLB3','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.change(d.querySelector('[data-lst-vinc-item="p-dg088"]'),false);await settle(10);
 assert.deepEqual([codigo(e,'MLB3'),e.text('MLB3','Estoque produto')],[['dg054 · SKU diferente','dg054.ci'],'270']);
});

// M-710 (10/12/2026, item 4: "Estoque produto: a soma (servidor)"): o estoque ao vivo da aba Produtos (M-300) não
// soma mais nada aqui. O número fica o do servidor até a próxima leitura da lista (o state seguinte), que traz o novo.
test('M-710: the live stock no longer changes Estoque produto — the server number stays until the list is read again, and then it is the new server one',async()=>{
 const e=await setup({...numeroDados(),tags:TAGS}),d=e.d,w=e.w;await e.listings();
 const ver=()=>['B0GXCF869N','MLB7991021066','MLB5','MLB3'].map(a=>e.text(a,'Estoque produto')),pedidos=e.lists().length,tr=e.row('B0GXCF869N');
 const muda=(...itens)=>w.__anuTeste.aoVivo(itens.map(([sku,n])=>({sku,balances:prod(sku,n).balances})));
 assert.deepEqual(ver(),['270','270','—','9']);
 muda(['DG054.SP',90],['dg054.ci+a001.ra',100],['x100.ci',5],['dg054.ra',null]);
 assert.deepEqual(ver(),['270','270','—','9'],'o número do servidor fica');assert.equal(e.row('B0GXCF869N'),tr,'a mesma linha');
 assert.equal(e.lists().length,pedidos,'sem ler a lista de novo');
 // A linha vinculada agora: o número que o servidor deu, que o ao vivo também não muda.
 e.cell('9100','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.type(d.querySelector('[data-lst-vinc-q]'),'dg088.ci');await wait(300);await settle(10);e.change(d.querySelector('[data-lst-vinc-item="p-dg088"]'),true);await settle(10);
 assert.equal(e.text('9100','Estoque produto'),'1.200');
 muda(['dg088.sp',20]);assert.equal(e.text('9100','Estoque produto'),'1.200');
 // O state seguinte: a lista relida traz o número novo do servidor, e a linha vinculada agora relê o dela.
 const no=sku=>e.f.state.products.find(p=>p.sku===sku);
 no('DG054.SP').balances=prod('x',90).balances;no('dg088.sp').balances=prod('x',20).balances;
 await w.__anuTeste.estado();await settle(20);
 assert.deepEqual(ver(),['260','270','—','9']);assert.equal(e.text('9100','Estoque produto'),'1.202');
 assert.equal(e.lists().length,pedidos+1);
});

// M-710: o mesmo número em toda linha do número é o do servidor, também com um código que só ele deixa de fora (aqui,
// excluído só na cópia; inativo no ERP, que a lista de Produtos ainda somaria): a tela não soma.
test('M-710: every row of a number has the same Estoque produto — the server one, also with a code only the server leaves out',async()=>{
 const dados=numeroDados();dados.products.push(prod('dg054.dv',500,{details:{status:'inactive'}}));
 const e=await setup({...dados,tags:TAGS,excluidosNaCopia:['dg054.dv']}),d=e.d,w=e.w;await e.listings();
 const ver=()=>['B0GXCF869N','9100'].map(a=>e.text(a,'Estoque produto'));
 assert.deepEqual(ver(),['270','—'],'sem os 500 do código que o servidor deixa fora');
 e.f.vincularResp=[200,{acao:'criado',vinculo:{id:'L9',product_id:'p-dg054',stock:7,last_sync_status:'ok',origem:'automatico',produto_sku:'dg054.ci',produto_nome:'DG054',produto_situacao:'A',situacao:'Vinculado',external_sku:'dg054.sp',updated_at:'2026-12-03T13:00:00Z'},envio:{status:'ok'},avisos:[]}];
 e.cell('9100','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.type(d.querySelector('[data-lst-vinc-q]'),'dg088.ci');await wait(300);await settle(10);e.change(d.querySelector('[data-lst-vinc-item="p-dg088"]'),true);await settle(10);
 assert.deepEqual(ver(),['270','270'],'a linha vinculada agora e as outras do número');
 // Ao vivo: nada muda; no state seguinte, as duas com o número novo do servidor; no Excel, o mesmo.
 const muda=(sku,n)=>w.__anuTeste.aoVivo([{sku,balances:prod(sku,n).balances}]);
 muda('dg054.ci',117);assert.deepEqual(ver(),['270','270']);
 e.f.state.products.find(p=>p.sku==='dg054.ci').balances=prod('x',117).balances;await w.__anuTeste.estado();await settle(20);
 assert.deepEqual(ver(),['269','269'],'o state seguinte traz o número novo do servidor, nas duas');
 w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');d.querySelector('[data-lst-excel]').click();await settle(10);
 assert.equal((Buffer.from(w.__planilha.bytes).toString('utf8').match(/<v>269<\/v>/g)||[]).length,2,'Excel');
 // Sem resposta do ERP na releitura: a linha vinculada agora fica com o número de antes.
 e.f.vendaFalha=true;e.f.state.products.find(p=>p.sku==='dg054.ci').balances=prod('x',100).balances;await w.__anuTeste.estado();await settle(20);
 assert.deepEqual(ver(),['252','269']);
});

test('M-359: only a "Vinculado" row has number and sum — a listing left on an excluded product shows none, nor after undoing back to it',async()=>{
 const dados=numeroDados(),velho={produto_id:'p-pi',produto_sku:'dg054.pi',produto_situacao:'E',antes_sku:'dg054.pi',estoque_anuncio:0,estoque_produto:999};
 dados.rows.push(linha('i-ml-atlas',{...velho,anuncio:'MLB6',nome_anuncio:'Excluído',sku_anuncio:'dg054.pi',situacao:'Sem vínculo',link_id:'N6'}),
  linha('i-ml-atlas',{...velho,anuncio:'MLB7',nome_anuncio:'Excluído, nada a vincular',sku_anuncio:'zz7',situacao:'Nada a vincular',motivo:'Produto excluído',link_id:'N7'}));
 const e=await setup({...dados,tags:TAGS}),d=e.d,w=e.w;await e.listings();
 e.change((d.querySelector('[data-lst-menu=layout]').click(),d.querySelector('[data-lst-layout-filter=situacao]').click(),e.option('situacao','nada_a_vincular')),true);await settle(10);
 const ver=a=>[codigo(e,a)[0],e.text(a,'Estoque produto')];
 assert.deepEqual([ver('MLB6'),ver('MLB7')],[['Vincular','—'],['Vincular','—']]);
 // Desfazer que volta ao produto excluído.
 e.f.desfazerResp={acao:'voltou_ao_excluido',vinculo:{id:'N1',product_id:'p-pi',produto_sku:'dg054.pi',produto_nome:'DG054',produto_situacao:'E',situacao:'Sem vínculo',origem:'automatico',stock:0,last_sync_status:'ok',external_sku:'dg054.sp',updated_at:'2026-12-03T13:00:00Z'},situacao:'Sem vínculo',desfeito_a_mao:false,avisos:[]};
 e.cell('B0GXCF869N','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.change(d.querySelector('[data-lst-pop=vincular] [data-lst-vinc-item]'),false);await settle(10);
 assert.deepEqual([ver('B0GXCF869N'),e.situacao('B0GXCF869N')[0]],[['Vincular','—'],'Sem vínculo']);
 // O estoque das outras tags mudando ao vivo não põe número nelas; o Excel é igual.
 w.__anuTeste.aoVivo([{sku:'dg054.ci',balances:prod('x',5).balances}]);
 assert.deepEqual(['B0GXCF869N','MLB6','MLB7'].map(a=>ver(a)[1]),['—','—','—']);
 w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');d.querySelector('[data-lst-excel]').click();await settle(10);
 const xml=Buffer.from(w.__planilha.bytes).toString('utf8');
 const linhas=[...xml.matchAll(/<row r="\d+">(.*?)<\/row>/g)].map(m=>m[1]);
 for(const a of ['B0GXCF869N','MLB6','MLB7'])assert.doesNotMatch(linhas.find(l=>l.includes(`>${a}<`)),/<v>(157|270|999)<\/v>/,a);
});

test('M-359: the Excel is like the screen, and the Filtrar of Código do produto lists and filters by number',async()=>{
 const e=await setup({...numeroDados(),tags:TAGS}),d=e.d,w=e.w;await e.listings();
 w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');
 d.querySelector('[data-lst-excel]').click();await settle(10);
 assert.deepEqual(e.last(),{...POR,estoque_de_venda:'1',todas:'1'});
 const xml=Buffer.from(w.__planilha.bytes).toString('utf8'),data=xml.slice(xml.lastIndexOf('<sheetData>'),xml.lastIndexOf('</sheetData>'));
 const rows=[...data.matchAll(/<row r="\d+">(.*?)<\/row>/g)].map(m=>[...m[1].matchAll(/<t xml:space="preserve">(.*?)<\/t>|<v>(.*?)<\/v>/g)].map(x=>x[1]??Number(x[2])));
 assert.deepEqual(rows.find(r=>r.includes('B0GXCF869N')).slice(-5),['dg054.sp','dg054',118,270,'Vinculado']);
 // Filtrar.
 const box=await codBox(e,'sku_produto');
 assert.deepEqual(codCalls(e).at(-1).params,{coluna:'produto',q:'',limite:'50',...POR});
 assert.deepEqual(codLabels(box).map(l=>l[0]),['(em branco)','b025.12','dg054','dg054+a001','x100','z2827.us']);
 e.change(d.querySelector('[data-lst-cod=codigo_produto][value=dg054]'),false);await settle(10);
 assert.deepEqual([e.last().codigo_produto_modo,e.last().codigo_produto],['menos','dg054']);assert.ok(!e.anuncios().includes('B0GXCF869N'));
});

test('M-359: codes marked in the Filtrar before the tags arrive become numbers, and the open box is read again',async()=>{
 const e=await setup(numeroDados()),d=e.d;await e.listings();
 let box=await codBox(e,'sku_produto');
 assert.deepEqual(codLabels(box).map(l=>l[0]),['(em branco)','b025.12','dg054.ci','dg054.sp+a001.sp','x100.sp','z2827.us']);
 e.change(d.querySelector('[data-lst-cod=codigo_produto][value="dg054.ci"]'),false);await settle(10);assert.equal(e.last().codigo_produto,'dg054.ci');
 e.change(d.querySelector('[data-lst-cod=codigo_produto][value="__branco__"]'),false);await settle(10);
 e.f.tags=TAGS;await e.w.__anuTeste.estado();await settle(20);
 assert.deepEqual([e.last().por_numero,e.last().codigo_produto],['1','dg054\n__branco__']);
 assert.deepEqual(codLabels(d.querySelector('[data-lst-layout-box=sku_produto]')),[['(em branco)',false],['b025.12',true],['dg054',false],['dg054+a001',true],['x100',true],['z2827.us',true]]);
 assert.ok(!e.anuncios().includes('B0GXCF869N'));
});

// M-467 (04/12/2026): a ordem das colunas pelo Layout (a função comum do app.js; as regras do arrasto e "uma função
// só" estão no ui.cjs, M-466). O jsdom não tem tela: o menu ganha linhas de 24px, uma embaixo da outra.
const ORDEM='erp.produtos2.anuncios.colunas_ordem';
async function ordemPagina(opts={},guardado=null){
 const e=await setup(opts),{w,d}=e;if(guardado!==null)w.localStorage.setItem(ORDEM,guardado);
 w.HTMLElement.prototype.getBoundingClientRect=function(){
  const lista=this.closest('.p2-layout-menu')?.querySelector('.p2-layout-options'),r=(top,height)=>({top,height,bottom:top+height,left:0,right:256,width:256});
  if(!lista||this===lista||!lista.contains(this))return lista?r(0,24*lista.children.length):r(0,0);
  let linha=this;while(linha.parentElement!==lista)linha=linha.parentElement;
  return r(24*[...lista.children].indexOf(linha)+Number(/,\s*(-?[\d.]+)px\)/.exec(linha.style.transform)?.[1]||0),24);
 };
 await e.listings();d.querySelector('[data-lst-menu=layout]').click();
 e.menu=()=>[...d.querySelectorAll('[data-lst-layout-row]')].map(l=>l.dataset.lstLayoutRow);
 e.caixa=k=>d.querySelector(`[data-lst-column="${k}"]`);
 const alca=k=>d.querySelector(`[data-lst-ordem="${k}"]`),ponteiro=(tipo,alvo,y)=>alvo.dispatchEvent(new w.PointerEvent(tipo,{bubbles:true,cancelable:true,pointerId:1,buttons:tipo==='pointerup'?0:1,clientX:50,clientY:y}));
 const meio=k=>alca(k).getBoundingClientRect().top+12;
 // Leva a linha até a outra e fica com o botão apertado; solta() solta e o navegador manda o clique em seguida.
 e.pega=(k,sobre)=>{const y=meio(sobre);ponteiro('pointerdown',alca(k),meio(k));ponteiro('pointermove',alca(k),y);};
 e.solta=async()=>{ponteiro('pointerup',d.body,0);e.caixa('conta').closest('label').click();await wait(5);};
 e.leva=async(k,sobre)=>{e.pega(k,sobre);await e.solta();};
 e.planilha=async()=>{
  w.eval('xlsxDownload=(name,bytes)=>{window.__planilha=bytes;}');d.querySelector('[data-lst-excel]').click();await settle(10);
  const xml=Buffer.from(w.__planilha).toString('utf8'),data=xml.slice(xml.lastIndexOf('<sheetData>'),xml.lastIndexOf('</sheetData>'));
  return [...data.matchAll(/<row r="\d+">(.*?)<\/row>/g)].map(m=>[...m[1].matchAll(/<t xml:space="preserve">(.*?)<\/t>|<v>(.*?)<\/v>/g)].map(x=>x[1]??Number(x[2])));
 };
 return e;
}
const FABRICA=['plataforma','conta','equipe','anuncio','variacao','nome_anuncio','nome_produto','sku_anuncio','sku_produto','estoque_anuncio','estoque_produto','situacao'];
const SITUACAO_DEPOIS_DA_CONTA=['plataforma','conta','situacao',...FABRICA.slice(2,-1)];

test('M-467: Situação between Conta and Equipe on the 2nd page — table, widths and Excel follow (Motivo last); no reading; page, filter and the open menu stay; the click of the drop does nothing',async()=>{
 const e=await ordemPagina({filler:150,situacoes:true}),{d,w}=e;
 assert.equal(d.querySelectorAll('[data-lst-layout-row]>.ordem-alca:first-child+label').length,12,'as 12 se movem');
 assert.equal(d.querySelector('[data-lst-menu-box=layout]>.catalog-bar-menu-head').textContent,'Marcar todas·Limpar·Ordem original');
 const filtrar=()=>d.querySelector('[data-lst-layout-filter=plataforma]').click();
 filtrar();e.change(e.option('plataforma','amazon'),false);await settle();
 d.querySelector('[data-lst-page="1"]').click();await settle();d.querySelector('[data-lst-menu=layout]').click();filtrar();
 const pagina=d.querySelector('.lst-pager span').textContent,linhas=e.anuncios(),leituras=e.f.calls.length,largura=d.querySelector('table.lst-grid').style.width,linha=linhas.at(-1),situacao=e.text(linha,'Situação');
 assert.match(pagina,/^101/);
 await e.leva('situacao','equipe');
 assert.deepEqual(e.headers(),['Plataforma','Conta','Situação','Anúncio','Anúncio variação','Código do anúncio','Código do produto','Estoque anúncio','Estoque produto']);
 assert.equal(e.row(linha).children[3].textContent,situacao);assert.equal(d.querySelectorAll('table.lst-grid col')[3].className,'lst-col-situacao');
 assert.deepEqual([d.querySelector('.lst-pager span').textContent,e.anuncios(),e.f.calls.length,d.querySelector('table.lst-grid').style.width],[pagina,linhas,leituras,largura]);
 assert.deepEqual(e.menu(),SITUACAO_DEPOIS_DA_CONTA);assert.equal(w.localStorage.getItem(ORDEM),JSON.stringify(SITUACAO_DEPOIS_DA_CONTA));
 assert.deepEqual([w.localStorage.getItem('erp.produtos2.produto_anuncio.colunas_ordem'),w.localStorage.getItem('erp.produtos2.anuncios.colunas')],[null,null]);
 assert.ok(e.caixa('conta').checked,'o clique de soltar não desmarca');
 assert.ok(e.option('plataforma','amazon').closest('[data-lst-layout-box=plataforma]'),'a caixa do Filtrar segue aberta');
 // Com a Plataforma no fim, a caixa aberta dela vai junto; marcar a Equipe: entra depois da Situação.
 await e.leva('plataforma','estoque_produto');
 assert.equal(d.querySelector('.p2-layout-options').lastElementChild.dataset.lstLayoutBox,'plataforma');
 e.change(e.caixa('equipe'),true);assert.deepEqual(e.headers().slice(0,3),['Conta','Situação','Equipe']);
 // Com os "Nada a vincular" na planilha, o Motivo continua no fim.
 d.querySelector('[data-lst-fora-mostrar]').click();await settle();
 assert.deepEqual((await e.planilha())[0],[...e.headers(),'Motivo']);
});

// 08/12/2026 (Marco: "queria que fosse possível também arrastar a própria coluna"): a coluna arrastada pelo próprio
// cabeçalho na tabela (ordemTh, app.js; as regras do arrasto estão no pedidos2.cjs). Aqui cada título tem 100px, um
// ao lado do outro; leva(de,ate) solta o título `de` na borda esquerda do `ate` (entra antes dele).
function arrastaTh(w,d){
 const antes=w.HTMLElement.prototype.getBoundingClientRect,espera=ms=>new Promise(r=>setTimeout(r,ms));
 w.HTMLElement.prototype.getBoundingClientRect=function(){
  if(this.matches('thead th')){const i=[...this.parentElement.children].indexOf(this);return {left:100*i,right:100*i+100,width:100,top:10,bottom:34,height:24,x:100*i,y:10};}
  return this.matches('table')?{left:0,right:3000,width:3000,top:10,bottom:610,height:600,x:0,y:10}:antes.call(this);
 };
 const pt=(tipo,alvo,x)=>alvo.dispatchEvent(new w.PointerEvent(tipo,{bubbles:true,cancelable:true,pointerId:1,buttons:tipo==='pointerup'?0:1,clientX:x,clientY:20}));
 return async(de,ate)=>{const x=ate.getBoundingClientRect().left+2;pt('pointerdown',de,de.getBoundingClientRect().left+50);pt('pointermove',de,x);pt('pointerup',d.body,x);de.click();await espera(5);};
}
const antesDe=(lista,id,alvo)=>{const r=lista.filter(k=>k!==id);r.splice(r.indexOf(alvo),0,id);return r;};
test('08/12: Anúncios — a column is dragged by its own header in the table; the Layout and the saved order follow, with no reading',async()=>{
 const e=await ordemPagina(),{d,w}=e,leva=arrastaTh(w,d);
 const ths=()=>[...d.querySelectorAll('table.lst-grid thead th[data-lst-ordem-th]')],cols=()=>ths().map(t=>t.getAttribute('data-lst-ordem-th'));
 const antes=cols(),menu=e.menu(),leituras=e.f.calls.length;
 assert.ok(antes.length>2);assert.deepEqual(antes,[...d.querySelectorAll('table.lst-grid thead th[data-column]')].map(t=>t.dataset.column),'todas as colunas se movem');
 await leva(ths()[2],ths()[0]);
 assert.deepEqual(cols(),[antes[2],antes[0],antes[1],...antes.slice(3)]);
 assert.deepEqual(JSON.parse(w.localStorage.getItem(ORDEM)),antesDe(menu,antes[2],antes[0]));assert.deepEqual(e.menu(),antesDe(menu,antes[2],antes[0]));
 assert.equal(e.f.calls.length,leituras);assert.equal(d.querySelectorAll('.ordem-levantada,.ordem-traco').length,0);
});

test('M-467: the new stock finds the cell in the new place; "Ordem original" clears only the order; Marcar todas and Limpar do not touch it',async()=>{
 const e=await ordemPagina({...numeroDados(),tags:TAGS}),{d,w}=e;
 await e.leva('estoque_produto','plataforma');assert.equal(e.headers()[0],'Estoque produto');
 // M-710: o número novo vem do servidor, no state seguinte (o ao vivo não muda mais o Estoque produto).
 e.f.state.products.find(p=>p.sku==='DG054.SP').balances=prod('x',90).balances;await w.__anuTeste.estado();await settle(20);
 assert.deepEqual([...e.row('B0GXCF869N').children].slice(1,3).map(td=>td.textContent),['260','Amazon']);
 const ordem=w.localStorage.getItem(ORDEM);assert.ok(ordem);
 for(const b of ['none','all']){d.querySelector(`[data-lst-layout-${b}]`).click();assert.deepEqual([w.localStorage.getItem(ORDEM),e.menu()[0]],[ordem,'estoque_produto']);}
 e.change(e.caixa('equipe'),false);const colunas=w.localStorage.getItem('erp.produtos2.anuncios.colunas'),leituras=e.f.calls.length;
 d.querySelector('[data-lst-ordem-original]').click();
 assert.deepEqual([w.localStorage.getItem(ORDEM),e.menu(),w.localStorage.getItem('erp.produtos2.anuncios.colunas'),e.f.calls.length],[null,FABRICA,colunas,leituras]);
 assert.equal(e.headers().length,11);assert.ok(d.activeElement.matches('[data-lst-ordem-original]'),'menu aberto, foco no botão');
});

test('M-467: the saved order — broken = factory, repeated and unknown out, a missing one after the one before it; Esc and a redraw in the middle change nothing',async()=>{
 for(const [texto,ordem] of [['{',FABRICA],['["situacao","xx","conta","situacao"]',['plataforma','situacao',...FABRICA.slice(1,-1)]]]){
  const e=await ordemPagina({},texto);
  assert.deepEqual(e.menu(),ordem);assert.equal(e.w.localStorage.getItem(ORDEM),texto,'ler não grava');
 }
 const e=await ordemPagina(),{d,w}=e,menu=d.querySelector('[data-lst-menu-box=layout]'),linhas=e.lists().length;
 e.pega('situacao','conta');w.__anuTeste.reler();await settle();
 assert.equal(d.querySelector('[data-lst-menu-box=layout]'),menu,'o redesenho espera');
 e.key(d.body,'Escape');await e.solta();await settle();
 assert.deepEqual([e.menu(),w.localStorage.getItem(ORDEM),e.caixa('conta').checked],[FABRICA,null,true]);
 assert.notEqual(d.querySelector('[data-lst-menu-box=layout]'),menu,'o que esperou sai depois, com o menu aberto');assert.ok(e.lists().length>linhas);
});

// M-658 (08/12/2026): o "Descrição do produto" é o nome de AGORA do cadastro do ERP (o products.name do state, como
// gravado), achado pelo código do produto vinculado; antes vinha o nome guardado na cópia do DaVinci
// (produto_nome da linha), que ficava antigo. Sem o produto no ERP, a célula fica vazia. A célula mostra
// o texto inteiro, sem "…" (.desc-inteira, só nela: o Nome do anúncio continua como é) e a coluna tem os 240px de
// sempre ou a largura do maior nome do cadastro (sem tela para medir, 6,5px por letra + 16 de recuo + 2 de folga).
test('M-658: Anúncios — the Descrição do produto is the current name of the ERP product (b007.8.12.20.24 = "Mala ABS 8.12.20.24"), whole and with no "…"; the Nome do anúncio stays as it is',async()=>{
 const longo='Uranyx A18 Pro Max - S5 Edition 16.128 + Fone UFB10 + Relogio',desc=Math.ceil(longo.length*6.5)+18;
 const prod=(sku,name)=>({sku,name,kind:'simple',components:[],balances:[{depot:'geral',physical:'1',reserved:'0',available:'1'}]});
 const rows=[
  linha('i-ml-atlas',{anuncio:'MLB1',nome_anuncio:'Kit 4 Malas ABS Rodinhas 360 Cadeado',sku_anuncio:'b007.8.12.20.24',produto_id:'p-b007',produto_sku:'b007.8.12.20.24',produto_nome:'Kit Malas ABS M4 tamanho 8.12.20.24 - Preto (antigo)',estoque_anuncio:5,estoque_produto:5,link_id:'L1'}),
  linha('i-sh-barbosa',{anuncio:'222',nome_anuncio:'Produto que saiu do ERP',sku_anuncio:'fora.ci',produto_id:'p-fora',produto_sku:'fora.ci',produto_nome:'Nome da cópia',estoque_anuncio:1,estoque_produto:1,link_id:'L2'}),
  linha('i-mg-vr',{anuncio:'sem-vinculo',nome_anuncio:'Sem vínculo',sku_anuncio:'nada'}),
 ];
 const e=await setupCom(fake({rows,products:[prod('b007.8.12.20.24','Mala ABS 8.12.20.24'),prod('dg900.ci',longo)]})),d=e.d;await e.listings();
 d.querySelector('[data-lst-menu=layout]').click();
 e.change(d.querySelector('[data-lst-column=nome_anuncio]'),true);e.change(d.querySelector('[data-lst-column=nome_produto]'),true);await settle();
 comCss(e);const css=el=>e.w.getComputedStyle(el),table=()=>d.querySelector('table.lst-grid');
 assert.equal(e.text('MLB1','Descrição do produto'),'Mala ABS 8.12.20.24','o nome de agora do cadastro, não o da cópia');
 assert.equal(e.cell('MLB1','Descrição do produto').title,'Mala ABS 8.12.20.24');
 assert.equal(e.text('222','Descrição do produto'),'—','sem o produto no ERP, não usa o texto antigo da cópia');
 assert.equal(e.text('sem-vinculo','Descrição do produto'),'—');
 // Só a célula do Descrição do produto ganha a classe; o Nome do anúncio continua como é (texto, classe e corte).
 const produto=e.cell('MLB1','Descrição do produto'),anuncio=e.cell('MLB1','Nome do anúncio');
 assert.equal(produto.className,'lst-name desc-inteira');assert.equal(anuncio.className,'lst-name');
 assert.equal(anuncio.textContent,'Kit 4 Malas ABS Rodinhas 360 Cadeado');
 assert.deepEqual([css(produto).overflow,css(produto).textOverflow,css(produto).whiteSpace],['visible','clip','nowrap']);
 assert.deepEqual([css(anuncio).overflow,css(anuncio).textOverflow],['hidden','ellipsis']);
 assert.equal(css(produto.parentElement).height,'34px');
 // A largura: o maior nome do cadastro (mesmo sem anúncio na página) no lugar dos 240px; as outras como estavam.
 assert.ok(desc>240);
 assert.equal(table().querySelector('col.lst-col-nome_produto').style.width,`${desc}px`);
 assert.equal(table().style.width,`${32+40+1792-72-240+desc}px`,'as 11 colunas à vista (sem a Equipe), com o Descrição do produto maior');
 assert.equal(table().style.minWidth,table().style.width);
 assert.equal(css(d.querySelector('[data-lst-frame]')).overflowX,'auto');
});


test('M-658: exact SKU selects the current ERP description, missing ERP products stay blank and Excel keeps its existing source',async()=>{
 const f=fake({products:[{sku:'Exact.SP',name:'Nome atual',kind:'simple',components:[],balances:[]}]});
 const e=await setupCom(f);
 const row={situacao:'Vinculado',produto_sku:'Exact.SP',produto_nome:'Nome da cópia'};
 const evaluate=(_fn,r)=>e.w.__anuTeste.description(r);
 assert.equal(evaluate('anuProdutoNome',row),'Nome atual');
 assert.equal(evaluate('anuProdutoNome',{...row,produto_sku:'exact.sp'}),'');
 assert.equal(evaluate('anuProdutoNome',{...row,produto_sku:'ausente'}),'');
 assert.equal(e.w.__anuTeste.excelValue('nome_produto',row),'Nome da cópia');
});

// ─── M-710 (10/12/2026): Estoque › Anúncios com as colunas Estoque Flex e Flex ─────────────────────────────────────
// Os números vêm do servidor (M-709: erp_local_tests/test_anuncios_m709.py); aqui, a tela: sem a linha de vistas, as 14
// colunas, as células, o Filtrar (o mesmo estado do Filtrar das duas colunas no Layout), o Excel e quem não vê o Flex.
// Sem as tags (o dublê devolve as linhas como estão): os números são os de cada linha, como o servidor os deu.
const FLEX_COLUNAS=['plataforma','conta','equipe','anuncio','variacao','nome_anuncio','nome_produto','sku_anuncio','sku_produto','estoque_anuncio','estoque_produto','estoque_flex','flex','situacao'];
const FLEX_ROTULOS=['Plataforma','Conta','Equipe','Anúncio','Anúncio variação','Nome do anúncio','Descrição do produto','Código do anúncio','Código do produto','Estoque anúncio','Estoque produto','Estoque Flex','Flex','Situação'];
function flexDados(){
 return {
  products:[prod('dg054.ci',118),prod('dg054.sp',132),prod('dg056.ci',-1),prod('b061.20',48),prod('dg088.ci',1182),prod('dg088.sp',18)],
  rows:[
   // Os exemplos do pedido (M-709): ML atlas dg054.ci 248 · 132 (.sp) · Ativado; dg056.ci −1 · Desativado; Amazon kfa sem Flex.
   linha('i-ml-atlas',{anuncio:'MLB8082121846',nome_anuncio:'DG054',sku_anuncio:'dg054.ci',produto_id:'p-54',produto_sku:'dg054.ci',estoque_anuncio:5,estoque_produto:248,link_id:'F1',armazem_flex:'.sp',estoque_flex:132,flex:'Ativado',flex_loja:'Desativado'}),
   linha('i-ml-atlas',{anuncio:'MLB5637295469',nome_anuncio:'DG056',sku_anuncio:'dg056.ci',produto_id:'p-56',produto_sku:'dg056.ci',estoque_anuncio:0,estoque_produto:-1,link_id:'F2',armazem_flex:'.sp',estoque_flex:-2,flex:'Desativado'}),
   linha('i-am-kfa',{anuncio:'B0KFA',external_id:'dg054.ci',chave_var:'B0KFA',nome_anuncio:'DG054 Amazon',sku_anuncio:'dg054.ci',produto_id:'p-54',produto_sku:'dg054.ci',estoque_anuncio:3,estoque_produto:248,link_id:'F4'}),
   linha('i-ml-atlas',{anuncio:'MLB9',nome_anuncio:'Sem registro',sku_anuncio:'zz.ci',produto_id:'p-zz',produto_sku:'zz.ci',estoque_anuncio:0,sem_registro_estoque:true,link_id:'F5',armazem_flex:'.sp',estoque_flex:0,flex:'Desativado'}),
   linha('i-ml-atlas',{anuncio:'MLB10',nome_anuncio:'Solto ML',sku_anuncio:'dg088.ci',estoque_anuncio:2,armazem_flex:'.sp',estoque_flex:0,flex:'Desativado',flex_loja:'Ativado'}),
   linha('i-sh-barbosa',{anuncio:'9100',variacao:'1',nome_anuncio:'Solto',sku_anuncio:'dg088.sp',estoque_anuncio:7}),
  ]};
}
const barraBotoes=d=>[...d.querySelectorAll('#anuncios-bar > .catalog-bar-filter > button, #anuncios-bar > button')].map(b=>b.textContent.trim());
// A planilha baixada: uma linha por anúncio, {cabeçalho: valor} (célula vazia = ausente).
async function planilhaFlex(e){
 e.w.eval('xlsxDownload=(name,bytes)=>{window.__planilha={name,bytes};}');
 e.d.querySelector('[data-lst-excel]').click();await settle(10);
 const xml=Buffer.from(e.w.__planilha.bytes).toString('utf8'),data=xml.slice(xml.lastIndexOf('<sheetData>'),xml.lastIndexOf('</sheetData>'));
 const linhas=[...data.matchAll(/<row r="\d+">(.*?)<\/row>/g)].map(m=>Object.fromEntries([...m[1].matchAll(/<c r="([A-Z]+)\d+"[^>]*>(?:<v>(.*?)<\/v>|<is><t xml:space="preserve">(.*?)<\/t><\/is>)<\/c>/g)].map(x=>[x[1],x[3]??Number(x[2])])));
 const cab=linhas[0],nomes=Object.values(cab);
 return {cabecalho:nomes,linhas:linhas.slice(1).map(l=>Object.fromEntries(Object.entries(l).map(([c,v])=>[cab[c],v])))};
}

test('M-710: who sees the Flex — no row of views; 14 columns in order, Estoque Flex and Flex checked in the factory Layout, draggable, 110px and centred; the cells are the server numbers, negative in red, "—", and Flex is plain text with the store tip',async()=>{
 const e=await setup({...flexDados(),flexAcesso:true}),d=e.d;await e.listings();
 assert.equal(e.f.calls.filter(c=>c.path==='/api/flex/acesso').length,1);
 // Itens 1 e 2: a tabela abre direto, sem a linha "Todos os anúncios | Anúncios Flex" nem nada da vista.
 for(const resto of ['.fx-subtabs','[data-flex-sub]','.flex-list','#fx-bar','[data-fx-cartao]','[data-fx-row]'])assert.equal(d.querySelector(resto),null,resto);
 assert.equal(d.querySelector('.anuncios-list').firstElementChild,d.getElementById('anuncios-bar'));
 assert.doesNotMatch(d.getElementById('content').textContent,/Todos os anúncios|Anúncios Flex|Sistema quer|Aprovar/);
 assert.equal(d.body.dataset.productsTab,'listings');
 // Item 3: as 14 na ordem; de fábrica as duas novas marcadas (Equipe e os dois nomes, como antes, não).
 assert.deepEqual(e.headers(),['Plataforma','Conta','Anúncio','Anúncio variação','Código do anúncio','Código do produto','Estoque anúncio','Estoque produto','Estoque Flex','Flex','Situação']);
 d.querySelector('[data-lst-menu=layout]').click();
 const linhas=[...d.querySelectorAll('[data-lst-layout-row]')];
 assert.deepEqual(linhas.map(l=>l.dataset.lstLayoutRow),FLEX_COLUNAS);
 assert.deepEqual(linhas.map(l=>l.querySelector('label').textContent),FLEX_ROTULOS);
 assert.deepEqual(linhas.filter(l=>l.querySelector('input').checked).map(l=>l.dataset.lstLayoutRow),FLEX_COLUNAS.filter(k=>!['equipe','nome_anuncio','nome_produto'].includes(k)));
 // Item 7: arrastáveis, com "Marcar todas · Limpar · Ordem original"; o "Filtrar" nas duas novas.
 assert.ok(linhas.every(l=>l.querySelector('.ordem-alca[data-lst-ordem]')));
 assert.deepEqual([...d.querySelectorAll('[data-lst-menu-box=layout] .catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar','Ordem original']);
 for(const k of ['estoque_flex','flex'])assert.equal(d.querySelector(`[data-lst-layout-filter=${k}]`).textContent,'Filtrar');
 d.querySelector('[data-lst-layout-all]').click();
 assert.deepEqual(e.headers(),FLEX_ROTULOS);
 // 110px, centradas (sem a classe dos nomes, que vão à esquerda).
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
 assert.ok(css.includes('.lst-grid .lst-col-estoque_flex,.lst-grid .lst-col-flex{width:110px}'));
 assert.ok(css.includes('.lst-grid>tbody>tr>td.lst-neg{color:rgb(185,28,28)}'));
 for(const k of ['estoque_flex','flex']){assert.ok(d.querySelector(`table.lst-grid col.lst-col-${k}`));assert.equal(d.querySelector(`table.lst-grid th[data-column=${k}]`).className,'');}
 // Itens 4 e 5: os números do servidor; negativo em vermelho; "—" sem número (no Estoque Flex e no Flex, a conta sem Flex).
 const ver=a=>['Estoque produto','Estoque Flex','Flex'].map(c=>e.text(a,c));
 assert.deepEqual(ver('MLB8082121846'),['248','132','Ativado']);
 assert.deepEqual(ver('MLB5637295469'),['-1','-2','Desativado']);
 assert.deepEqual(['Estoque produto','Estoque Flex'].map(c=>e.cell('MLB5637295469',c).className),['lst-neg','lst-neg']);
 assert.deepEqual(['Estoque produto','Estoque Flex'].map(c=>e.cell('MLB8082121846',c).className),['','']);
 assert.deepEqual(ver('B0KFA'),['248','—','—'],'Amazon kfa: a conta sem Flex');
 assert.deepEqual(ver('MLB9'),['—','0','Desativado'],'o código sem registro no Estoque: vazio na tela');
 assert.deepEqual(ver('MLB10'),['—','0','Desativado'],'ML sem vínculo: 0 e Desativado');
 assert.deepEqual(ver('9100'),['—','—','—']);
 // Flex: texto simples (sem cor, pílula nem símbolo); a dica é o Flex lido na loja; sem leitura, sem dica.
 const flex=a=>e.cell(a,'Flex');
 assert.deepEqual([flex('MLB8082121846').children.length,flex('MLB8082121846').className,flex('MLB8082121846').title],[0,'','Hoje na loja: Desativado']);
 assert.equal(flex('MLB10').title,'Hoje na loja: Ativado');
 for(const a of ['MLB5637295469','B0KFA','9100'])assert.equal(flex(a).hasAttribute('title'),false,a);
});

test('M-710: Filtrar — ESTOQUE FLEX and FLEX in A–Z with checkboxes and one "Marcar todas · Limpar"; the server gets the checked; on = the filled button; the same state as the Layout Filtrar of the two columns',async()=>{
 const e=await setup({...flexDados(),flexAcesso:true}),d=e.d;await e.listings();
 // Item 6: Busca | Plataforma | Contas | Equipes | Filtrar | Layout | Excel | Atualizar | "N anúncios".
 assert.deepEqual(barraBotoes(d),['Plataforma','Contas','Equipes','Filtrar','Layout','Excel','Atualizar']);
 assert.equal(d.querySelector('[data-lst-count]').textContent,'6 anúncios · 0 selecionados');
 const filtrar=()=>d.querySelector('[data-lst-menu=filtrar]'),box=()=>d.querySelector('[data-lst-menu-box=filtrar]');
 const caixas=()=>[...box().querySelectorAll('label')].map(l=>[l.querySelector('input').dataset.lstOption,l.textContent,l.querySelector('input').checked]);
 assert.equal(filtrar().classList.contains('is-filtered'),false);assert.equal(filtrar().getAttribute('aria-haspopup'),'true');
 filtrar().click();
 assert.equal(box().getAttribute('role'),'group');assert.equal(filtrar().getAttribute('aria-expanded'),'true');
 assert.deepEqual([...box().querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 assert.deepEqual([...box().querySelectorAll('.lst-menu-grupo')].map(g=>g.textContent),['Estoque Flex','Flex']);
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
 assert.match(css,/\n\.lst-menu-grupo\{[^}]*text-transform:uppercase/,'os títulos em maiúsculas (ESTOQUE FLEX, FLEX)');
 assert.deepEqual(caixas(),[['estoque_flex','Com estoque',true],['estoque_flex','Sem Flex',true],['estoque_flex','Zerado',true],['flex','Ativado',true],['flex','Desativado',true],['flex','Sem Flex',true]]);
 // Desmarcar "Desativado": vai ao ERP o que ficou marcado; o botão fica cheio (.is-filtered); o menu e o foco ficam.
 e.change(e.option('flex','desativado'),false);await settle();
 assert.deepEqual([e.last().flex,e.last().estoque_flex],['ativado,sem_flex',undefined]);
 assert.deepEqual(e.anuncios(),['B0KFA','MLB8082121846','9100']);
 assert.equal(filtrar().textContent.trim(),'Filtrar');assert.ok(filtrar().classList.contains('is-filtered'));
 assert.ok(css.includes(':root[data-tema] .catalog-bar .catalog-bar-button.is-filtered,:root[data-tema] .catalog-bar .catalog-bar-button.is-filtered:hover{background-color:var(--tema)'),'cheio da cor do tema');
 assert.ok(box());assert.equal(d.activeElement,e.option('flex','desativado'));
 // O mesmo estado no "Filtrar" da coluna Flex no Layout; marcar lá desliga o da barra.
 d.querySelector('[data-lst-menu=layout]').click();assert.equal(box(),null,'um menu por vez');
 assert.ok(d.querySelector('[data-lst-menu=layout]').classList.contains('is-filtered'));
 assert.equal(d.querySelector('[data-lst-layout-filter=flex]').textContent,'Filtro ligado');assert.equal(d.querySelector('[data-lst-layout-filter=estoque_flex]').textContent,'Filtrar');
 d.querySelector('[data-lst-layout-filter=flex]').click();
 assert.deepEqual([...d.querySelectorAll('[data-lst-layout-box=flex] label')].map(l=>[l.textContent,l.querySelector('input').checked]),[['Ativado',true],['Desativado',false],['Sem Flex',true]]);
 e.change(e.option('flex','desativado'),true);await settle();
 assert.equal(e.last().flex,undefined);assert.equal(filtrar().classList.contains('is-filtered'),false);
 // E o contrário: o Estoque Flex desmarcado no Layout aparece no Filtrar da barra.
 d.querySelector('[data-lst-layout-filter=estoque_flex]').click();
 e.change(e.option('estoque_flex','zerado'),false);await settle();
 assert.equal(e.last().estoque_flex,'com_estoque,sem_flex');assert.deepEqual(e.anuncios(),['B0KFA','MLB8082121846','9100']);
 filtrar().click();
 assert.deepEqual(caixas().map(c=>c[2]),[true,true,false,true,true,true]);assert.ok(filtrar().classList.contains('is-filtered'));
 // Limpar: nada marcado = nenhum anúncio, sem perguntar ao ERP; Marcar todas volta (os dois grupos).
 const pedidos=e.lists().length;
 d.querySelector('[data-lst-filtrar-none]').click();await settle();
 assert.equal(e.lists().length,pedidos);assert.equal(d.querySelector('[data-lst-count]').textContent,'0 anúncios · 0 selecionados');
 assert.ok(caixas().every(c=>!c[2]));assert.equal(d.activeElement,d.querySelector('[data-lst-filtrar-none]'));
 d.querySelector('[data-lst-filtrar-all]').click();await settle();
 assert.deepEqual([e.last().flex,e.last().estoque_flex],[undefined,undefined]);assert.ok(caixas().every(c=>c[2]));
 assert.equal(filtrar().classList.contains('is-filtered'),false);assert.equal(d.querySelector('[data-lst-count]').textContent,'6 anúncios · 0 selecionados');
 // Esc fecha e o foco volta ao botão.
 e.key(d.activeElement,'Escape');assert.equal(box(),null);assert.equal(d.activeElement,filtrar());
});

test('M-710: Excel with Estoque Flex as a number and Flex as text, in the Layout order; the code with no stock record says "Sem registro no Estoque"',async()=>{
 const e=await setup({...flexDados(),flexAcesso:true}),{d,w}=e;
 w.localStorage.setItem('erp.produtos2.anuncios.colunas_ordem',JSON.stringify(['flex','plataforma','conta','anuncio','estoque_flex','estoque_produto','situacao']));
 await e.listings();
 assert.equal(e.headers()[0],'Flex');
 const {cabecalho,linhas}=await planilhaFlex(e);
 assert.deepEqual(e.last(),{estoque_de_venda:'1',todas:'1'});
 assert.deepEqual(cabecalho,e.headers(),'as colunas e a ordem do Layout');
 assert.ok(cabecalho.indexOf('Estoque Flex')<cabecalho.indexOf('Estoque produto'));
 const de=a=>{const l=linhas.find(x=>x['Anúncio']===a);return [l['Estoque produto'],l['Estoque Flex'],l['Flex']];};
 assert.deepEqual(de('MLB8082121846'),[248,132,'Ativado']);
 assert.deepEqual(de('MLB5637295469'),[-1,-2,'Desativado']);
 assert.deepEqual(de('B0KFA'),[248,undefined,undefined],'a conta sem Flex: vazias');
 assert.deepEqual(de('MLB9'),['Sem registro no Estoque',0,'Desativado']);
 assert.deepEqual(de('MLB10'),[undefined,0,'Desativado']);
 // Sem as duas no Layout, a planilha também fica sem elas.
 d.querySelector('[data-lst-menu=layout]').click();
 e.change(d.querySelector('[data-lst-column=flex]'),false);e.change(d.querySelector('[data-lst-column=estoque_flex]'),false);
 const sem=await planilhaFlex(e);
 assert.deepEqual(sem.cabecalho,e.headers());assert.ok(!sem.cabecalho.includes('Flex')&&!sem.cabecalho.includes('Estoque Flex'));
});

test('M-710: who does not see the Flex — no Estoque Flex nor Flex in the table, the Layout or the Excel, no Filtrar; Estoque produto is the server one',async()=>{
 const e=await setup(flexDados()),d=e.d;await e.listings();
 assert.equal(e.f.calls.filter(c=>c.path==='/api/flex/acesso').length,1);
 assert.deepEqual(e.headers(),['Plataforma','Conta','Anúncio','Anúncio variação','Código do anúncio','Código do produto','Estoque anúncio','Estoque produto','Situação']);
 assert.deepEqual(barraBotoes(d),['Plataforma','Contas','Equipes','Layout','Excel','Atualizar']);
 assert.equal(d.querySelector('[data-lst-menu=filtrar]'),null,'sem o grupo no Filtrar (e sem o botão)');
 d.querySelector('[data-lst-menu=layout]').click();
 assert.deepEqual([...d.querySelectorAll('[data-lst-layout-row]')].map(l=>l.dataset.lstLayoutRow),FABRICA);
 d.querySelector('[data-lst-layout-all]').click();assert.equal(e.headers().length,12);
 const {cabecalho}=await planilhaFlex(e);
 assert.deepEqual(cabecalho,e.headers());
 for(const c of e.lists())assert.ok(!('flex' in c.params)&&!('estoque_flex' in c.params));
 assert.deepEqual([e.text('MLB5637295469','Estoque produto'),e.cell('MLB5637295469','Estoque produto').className],['-1','lst-neg']);
 assert.equal(e.text('MLB8082121846','Estoque produto'),'248');
});

test('M-710: Vincular and Desfazer — the row gets the server numbers of the product (GET /api/erp-local/anuncios/venda): Estoque produto, Estoque Flex and Flex; the store tip stays; with no answer, "—"',async()=>{
 const e=await setup({...flexDados(),flexAcesso:true}),d=e.d;e.f.flex={'i-ml-atlas':'.sp'};await e.listings();
 const ver=a=>['Estoque produto','Estoque Flex','Flex'].map(c=>e.text(a,c)),venda=()=>e.f.calls.filter(c=>c.path==='/api/erp-local/anuncios/venda');
 const vincular=async(a,q,id)=>{e.cell(a,'Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);e.type(d.querySelector('[data-lst-vinc-q]'),q);await wait(300);await settle(10);e.change(d.querySelector(`[data-lst-vinc-item="${id}"]`),true);await settle(10);};
 e.f.vincularResp=[200,{acao:'criado',vinculo:{id:'L9',product_id:'p-dg088',stock:7,last_sync_status:'ok',origem:'manual',produto_sku:'dg088.ci',produto_nome:'DG088',produto_situacao:'A',situacao:'Vinculado',external_sku:'dg088.ci',updated_at:'2026-12-10T13:00:00Z'},envio:{status:'ok'},avisos:[]}];
 // ML atlas (Flex no .sp): a soma do número dg088 (1.182 + 18) e o Disponível do dg088.sp.
 await vincular('MLB10','dg088.ci','p-dg088');
 assert.deepEqual(ver('MLB10'),['1.200','18','Ativado']);assert.equal(e.cell('MLB10','Flex').title,'Hoje na loja: Ativado','a dica é do anúncio: fica');
 assert.deepEqual(venda().at(-1).params,{produto_sku:'dg088.ci',integration_id:'i-ml-atlas'});assert.equal(venda().at(-1).method,'GET');
 // Desfazer: sem vínculo = "—", 0 e Desativado.
 e.cell('MLB10','Código do produto').querySelector('[data-lst-vincular]').click();await settle(10);
 e.change(d.querySelector('[data-lst-vinc-item="p-dg088"]'),false);await settle(10);
 assert.deepEqual(ver('MLB10'),['—','0','Desativado']);assert.deepEqual(venda().at(-1).params,{produto_sku:'',integration_id:'i-ml-atlas'});
 // Conta sem Flex (Shopee barbosa): Estoque Flex e Flex "—".
 await vincular('9100','dg088.ci','p-dg088');assert.deepEqual(ver('9100'),['1.200','—','—']);
 // Sem resposta do ERP: os três "—" (a mensagem é a do vínculo gravado, sem erro).
 e.f.vendaFalha=true;await vincular('MLB10','dg088.ci','p-dg088');
 assert.deepEqual(ver('MLB10'),['—','—','—']);assert.match(e.notice(),/^Vinculado a dg088\.ci \(manual\)\./);assert.ok(!d.getElementById('notice').classList.contains('error'));
 // Nada disso grava no ERP: só leituras.
 assert.ok(venda().every(c=>c.method==='GET'));
});

test('Prévia 144: renamed in the cadastro, the newest reading wins on Anúncios — cells and the Plataforma filter together (codes stay the keys)',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const ml=e.f.rows.find(r=>r.plataforma==='ml').anuncio;
 assert.equal(e.text(ml,'Plataforma'),'ML');
 // Uma resposta mais nova (a da Produto x Anúncio, por exemplo) trouxe o cadastro renomeado; o state é o de antes.
 e.w.erpPlataformasGuardar([...CADASTRO.filter(p=>p.codigo!=='ml'),{codigo:'ml',nome:'Meli',ordem:1}]);
 e.w.__anuTeste.reler();await settle();
 assert.equal(e.text(ml,'Plataforma'),'Meli');
 d.querySelector('[data-lst-menu=plataforma]').click();
 assert.deepEqual(e.menuLabels(),['Amazon','Magalu','Meli','Shopee'],'o filtro com o mesmo nome das células, A–Z');
 assert.ok(e.option('plataforma','ml'),'a opção continua pelo código');
});

// ─── M-815 (Harry 12/12/2026): o menu novo do Atualizar ──────────────────────────────────────────
const UM_ACHOU={numero:'MLB8094781938',plataforma:'ml',contas_procuradas:2,encontrado:true,lidos:2,vinculados:1,criados_sem_tag:0,ja_vinculados:0,sem_vinculo:1,contas:[{integration_id:'i-ml-atlas',conta:'atlas',plataforma:'ml',variacoes:2,guardadas:2,vinculados:1,ja_vinculados:0,sem_vinculo:1,mudancas:[]}],erros:[],message:null,lido_em:'2026-11-29T13:00:00Z'};

test('M-815: Um anúncio — vem marcado com o campo do número; Enter lê na hora (mesmo com outra rodada), o aviso diz o que mudou e a lista relê quando a cópia chega; não achou fica no menu',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.listings();
 Object.assign(w.__anuTeste.tempos,{tarefa:10,copia:10});
 e.f.contasResp={...e.f.contasResp,em_andamento:{job_id:'X',message:'Já tem o Geral rodando, de ana, desde 13:10. Tente quando terminar.'}};
 d.querySelector('[data-atualizar-menu]').click();await settle();
 const menu=()=>d.querySelector('[data-atualizar-box]'),campo=()=>menu().querySelector('[data-atualizar-numero]');
 assert.ok(menu().querySelector('[data-atualizar-modo][value=um]').checked);
 assert.equal(campo().getAttribute('placeholder'),'Número do anúncio (MLB, ASIN ou ID)');
 assert.equal(campo().getAttribute('aria-label'),'Número do anúncio (MLB, ASIN ou ID)');
 assert.equal(d.activeElement,campo(),'o foco vai para o número');
 assert.ok(menu().classList.contains('lst-atualizar-novo'),'o menu de 330px');
 // Não achou: o aviso fica no menu, com o número para corrigir.
 e.type(campo(),' mlb999 ');
 e.key(campo(),'Enter');await settle();
 assert.deepEqual(e.posts('/api/anuncios/atualizar-um').map(p=>p.body),[{numero:'mlb999'}]);
 assert.equal(e.posts('/api/anuncios/atualizar-um')[0].credentials,'same-origin');
 assert.ok(menu(),'o menu continua aberto');
 assert.equal(menu().querySelector('.lst-erro').textContent,'Anúncio não encontrado em nenhuma conta.');
 assert.equal(campo().value,' mlb999 ');
 // Achou: o menu fecha, o aviso diz o que mudou e a lista relê depois da cópia nova.
 e.f.umResp=[200,UM_ACHOU];
 e.f.refs=['2026-11-29T12:00:00Z','2026-11-29T13:00:30Z'];
 const listasAntes=e.lists().length;
 e.type(campo(),'MLB8094781938');
 assert.equal(menu().querySelector('.lst-erro'),null,'digitar apaga o aviso');
 menu().querySelector('[data-atualizar-go]').click();await settle();
 assert.equal(menu(),null,'o menu fecha');
 assert.equal(e.notice(),'Anúncio MLB8094781938 (atlas · ML): 2 lidos · 1 vinculado · 1 continua sem vínculo. A lista relê sozinha em instantes.');
 await until(()=>e.lists().length>listasAntes,'a lista relida');
 assert.equal(e.posts('/api/erp-local/anuncios/releitura').length,1);
 // Não abriu tarefa nem a faixa: o Um anúncio não entra na trava de massa.
 assert.equal(e.posts('/api/anuncios/atualizar-contas').length,0);
 assert.ok(d.querySelector('[data-atualizar-faixa]').hidden);
 assert.equal(e.f.calls.filter(c=>c.path==='/api/jobs/J1').length,0);
 // Conta com erro: diz qual e o motivo.
 e.f.umResp=[200,{...UM_ACHOU,erros:[{conta:'dream',motivo:'RuntimeError: 401 token.'}]}];
 d.querySelector('[data-atualizar-menu]').click();await settle();
 e.type(campo(),'MLB8094781938');menu().querySelector('[data-atualizar-go]').click();await settle();
 assert.match(e.notice(),/Conta com erro: dream \(RuntimeError: 401 token\)\./);
 // Número que o DaVinci não reconhece: a mensagem dele.
 e.f.umResp=[400,{detail:{code:'numero_invalido',message:'Não reconheci esse número. Use o MLB do Mercado Livre, o ASIN da Amazon ou o ID.'}}];
 d.querySelector('[data-atualizar-menu]').click();await settle();
 e.type(campo(),'??');menu().querySelector('[data-atualizar-go]').click();await settle();
 assert.match(menu().querySelector('.lst-erro').textContent,/Não reconheci esse número/);
});

test('M-815: Por conta com a hora da última leitura; Anúncios novos e Só vincular mandam as contas certas, cada opção com a sua dica',async()=>{
 const e=await setup(),d=e.d;await e.listings();
 const agora=new Date(),hoje=new Date(agora.getFullYear(),agora.getMonth(),agora.getDate(),10,25),antes=new Date(2026,11,11,10,4);
 const pela=id=>e.f.contasResp.contas.find(c=>c.integration_id===id);
 e.f.contasResp={...e.f.contasResp,contas:e.f.contasResp.contas.map(c=>({...c,guarda_variacoes:c.plataforma!=='magalu',ultima_lida:c.integration_id==='i-ml-atlas'?{resultado:'lida_inteira',iniciou_em:hoje.toISOString(),terminou_em:hoje.toISOString()}:c.integration_id==='i-sh-atlas'?{resultado:'incompleta',iniciou_em:antes.toISOString(),terminou_em:antes.toISOString()}:null}))};
 assert.ok(pela('i-mg-vr'),'a Magalu vem em /contas');
 d.querySelector('[data-atualizar-menu]').click();await settle();
 const menu=()=>d.querySelector('[data-atualizar-box]');
 e.change(menu().querySelector('[data-atualizar-modo][value=por_conta]'),true);
 const lida=id=>menu().querySelector(`[data-atualizar-lida="${id}"]`);
 assert.equal(lida('i-ml-atlas').textContent,'lida hoje 10:25');
 assert.equal(lida('i-sh-atlas').textContent,'lida 11/12 10:04');
 assert.equal(lida('i-sh-barbosa').textContent,'nunca lida');
 assert.ok(lida('i-sh-barbosa').classList.contains('is-nunca'),'nunca lida em vermelho');
 assert.ok(!lida('i-ml-atlas').classList.contains('is-nunca'));
 const dicas={um:'Lê só esse anúncio e já vincula, em segundos. Roda mesmo com outra leitura em andamento.',novos:'Lê só o que foi criado ou mudou na loja desde a última leitura de cada conta, e já vincula.',por_conta:'Lê tudo das contas marcadas e já vincula. Pode levar alguns minutos por conta.',geral:'Lê tudo de todas as contas e já vincula.',so_vincular:'Vincula pelo código os anúncios já lidos que estão sem vínculo. Não lê a loja; leva segundos.'};
 for(const [modo,dica] of Object.entries(dicas)){e.change(menu().querySelector(`[data-atualizar-modo][value=${modo}]`),true);assert.equal(menu().querySelector('[data-atualizar-dica]').textContent,dica,modo);}
 // Só vincular: as contas que guardam os anúncios lidos (a Magalu não).
 menu().querySelector('[data-atualizar-go]').click();await settle();
 assert.deepEqual(e.posts('/api/anuncios/atualizar-contas').at(-1).body,{integration_ids:['i-ml-atlas','i-sh-atlas','i-sh-barbosa'],modo:'so_vincular'});
});

test('M-815: Anúncios novos lê todas as contas da pessoa (não só as filtradas) e o aviso do fim diz N lidos · N novos · N vinculados · N continuam sem vínculo e as contas com erro',async()=>{
 const e=await setup(),d=e.d,w=e.w;await e.listings();
 Object.assign(w.__anuTeste.tempos,{tarefa:10,copia:10});
 d.querySelector('[data-lst-menu=plataforma]').click();
 for(const p of ['amazon','magalu','ml'])e.change(e.option('plataforma',p),false);
 await settle();
 e.f.jobs=[{id:'J1',status:'succeeded',total:4,processed:4,finished_at:'2026-11-29T13:00:00Z',result:{modo:'novos',contas:4,feitas:4,anuncios_lidos:1234,novos:12,vinculos_criados:8,vinculos_movidos:0,sem_vinculo:1,aviso:'Contas 1 com erro.',contas_com_problema:[{conta:'VR',plataforma:'magalu',plataforma_nome:'Magalu',resultado:'erro',motivo:'magalu_list_failed status=401.'}]}}];
 e.f.refs=['2026-11-29T13:01:00Z'];
 d.querySelector('[data-atualizar-menu]').click();await settle();
 const menu=()=>d.querySelector('[data-atualizar-box]');
 e.change(menu().querySelector('[data-atualizar-modo][value=novos]'),true);
 menu().querySelector('[data-atualizar-go]').click();await settle();
 assert.deepEqual(e.posts('/api/anuncios/atualizar-contas').at(-1).body,{integration_ids:['i-mg-vr','i-ml-atlas','i-sh-atlas','i-sh-barbosa'],modo:'novos'},'todas as da pessoa, na ordem do DaVinci');
 await until(()=>/Atualizar terminou/.test(e.notice()),'o fim');
 assert.equal(e.notice(),'Atualizar terminou: 1.234 lidos · 12 novos · 8 vinculados · 1 continua sem vínculo. Conta com erro: VR · Magalu (magalu_list_failed status=401). A lista já mostra a leitura nova.');
});

test('M-814: ao abrir a aba, o vínculo dos já lidos é pedido ao servidor UMA vez, em silêncio; começou e criou vínculo = a lista relê quando a cópia chega',async()=>{
 // A chave desligada (a de fábrica): a resposta diz "desligado" e nada mais acontece.
 const e=await setup(),d=e.d;await e.listings();
 assert.equal(e.posts('/api/anuncios/vincular-ao-abrir').length,1);
 d.querySelector('[data-products-view=listings]').click();await settle();
 assert.equal(e.posts('/api/anuncios/vincular-ao-abrir').length,1,'uma vez por abertura da tela');
 assert.equal(e.f.calls.filter(c=>c.path.startsWith('/api/jobs/')).length,0);
 assert.equal(e.notice(),'','sem aviso');
 // Ligada no servidor: segue a tarefa e relê a lista.
 const f=fake();
 f.aoAbrirResp=[200,{iniciado:true,motivo:null,job_id:'J-ABRIR'}];
 f.jobsAoAbrir=[{id:'J-ABRIR',status:'running',result:{}},{id:'J-ABRIR',status:'succeeded',finished_at:'2026-11-29T13:00:00Z',result:{vinculos_criados:3}}];
 f.refs=['2026-11-29T13:00:30Z'];
 const e2=await setupCom(f);e2.w.__anuTeste.tempos.tarefa=10;e2.w.__anuTeste.tempos.copia=10;
 await e2.listings();
 const antes=e2.lists().length;
 await until(()=>e2.lists().length>antes,'a lista relida');
 assert.ok(f.calls.filter(c=>c.path==='/api/jobs/J-ABRIR').length>=2);
 assert.equal(e2.posts('/api/erp-local/anuncios/releitura').length,1);
 assert.ok(e2.d.querySelector('[data-atualizar-faixa]').hidden,'sem faixa');
 assert.equal(e2.notice(),'','sem aviso');
});

// ─── M-813 (13/12/2026): marcar e excluir anúncios, só do DaVinci, com lixeira ─────────────────────
const marca=(d,chave)=>d.querySelector(`[data-lst-marca="${chave}"]`);
const fimDaBarra=d=>{
 const fim=d.querySelector('#anuncios-bar .catalog-bar-end');
 return {fim,todos:fim.querySelector('[data-lst-marca-todos]'),lixo:fim.querySelector('[data-lst-excluir]'),lixeira:fim.querySelector('[data-lst-lixeira]'),conta:fim.querySelector('[data-lst-count]').firstChild.textContent,limpar:fim.querySelector('[data-lst-marca-limpar]')};
};
test('M-813: a 1ª coluna (32px, cabeçalho vazio) com a caixinha; o fim da barra — Selecionar todos (a página), a lixeira apagada sem nada marcado e "N anúncios · N selecionados"; a marcação vale entre páginas e sai com ×, busca e filtro',async()=>{
 const e=await setup({filler:120}),{d,w}=e;await e.listings();
 const th=d.querySelector('table.lst-grid thead th');
 assert.ok(th.classList.contains('lst-check'));assert.equal(th.textContent,'');
 assert.equal(d.querySelector('table.lst-grid col').className,'lst-col-marca');
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
 assert.match(css,/\.lst-grid \.lst-col-marca\{width:32px\}/);
 const linhas=()=>[...d.querySelectorAll('table.lst-grid tbody tr[data-lst-row]')];
 assert.ok(linhas().every(tr=>tr.children[0].querySelector('input[type=checkbox][data-lst-marca]')),'a caixinha em toda linha');
 let b=fimDaBarra(d);
 assert.equal(b.fim.querySelector('label.catalog-bar-check').textContent,'Selecionar todos');
 assert.equal(b.todos.checked,false);assert.equal(b.lixo.disabled,true);assert.equal(b.lixo.getAttribute('aria-label'),'Excluir selecionados');
 assert.equal(b.conta,'127 anúncios · 0 selecionados');assert.equal(b.limpar,null);assert.ok(b.lixeira,'o botão Lixeira (quem pode excluir)');
 // A ordem do fim, como na aba Produtos: Selecionar todos, a lixeira, (Lixeira) e a contagem.
 assert.deepEqual([...b.fim.children].map(x=>x.matches('label')?'todos':x.dataset.lstExcluir!==undefined?'lixo':x.dataset.lstLixeira!==undefined?'lixeira':'conta'),['todos','lixo','lixeira','conta']);
 const [a,c]=linhas().map(tr=>tr.dataset.lstRow);
 e.change(marca(d,a),true);await settle();e.change(marca(d,c),true);await settle();
 b=fimDaBarra(d);assert.equal(b.conta,'127 anúncios · 2 selecionados');assert.equal(b.lixo.disabled,false);assert.ok(b.limpar);assert.equal(b.todos.checked,false);
 assert.equal(marca(d,a).checked,true,'redesenhou marcada');
 // Selecionar todos: as 100 linhas que a página mostra; de novo, desmarca as da página.
 e.change(fimDaBarra(d).todos,true);await settle();
 assert.equal(fimDaBarra(d).conta,'127 anúncios · 100 selecionados');assert.equal(fimDaBarra(d).todos.checked,true);
 assert.ok(linhas().every(tr=>tr.children[0].firstChild.checked));
 d.querySelector('[data-lst-page="1"]').click();await settle();
 assert.equal(fimDaBarra(d).conta,'127 anúncios · 100 selecionados','a marcação vale entre páginas');assert.equal(fimDaBarra(d).todos.checked,false);
 e.change(linhas()[0].children[0].firstChild,true);await settle();
 assert.equal(fimDaBarra(d).conta,'127 anúncios · 101 selecionados');
 d.querySelector('[data-lst-page="-1"]').click();await settle();
 e.change(fimDaBarra(d).todos,false);await settle();
 assert.equal(fimDaBarra(d).conta,'127 anúncios · 1 selecionado');
 fimDaBarra(d).limpar.click();await settle();
 assert.equal(fimDaBarra(d).conta,'127 anúncios · 0 selecionados');assert.equal(fimDaBarra(d).lixo.disabled,true);
 // A busca e um filtro limpam a marcação (a lista é outra).
 e.change(linhas()[0].children[0].firstChild,true);await settle();
 const busca=d.querySelector('#anuncios-bar [name=query]');e.type(busca,'Z filler 00');await wait(300);await settle();
 assert.match(fimDaBarra(d).conta,/ · 0 selecionados$/);
 e.change(linhas()[0].children[0].firstChild,true);await settle();assert.match(fimDaBarra(d).conta,/ · 1 selecionado$/);
 d.querySelector('[data-lst-menu=plataforma]').click();e.change(e.option('plataforma','amazon'),false);await settle();
 assert.match(fimDaBarra(d).conta,/ · 0 selecionados$/);
 assert.equal(e.posts('/api/anuncios-lixeira/excluir-varios').length,0,'marcar não pede nada');
});
test('M-813: Excluir — confere, pergunta "Excluir N anúncios? Saem só do DaVinci; o anúncio na loja não muda.", exclui só os que podem; o recusado fica marcado com o motivo embaixo da Situação; as linhas somem e a cópia é relida',async()=>{
 const e=await setup(),{d,f}=e;await e.listings();
 const [k1,k2,k3]=['MLB5556040565','dg088-ci-a001-ci','333'].map(f.key);
 f.lixRecusa[k1]='vinculado — desvincule antes';
 for(const k of [k1,k2,k3]){e.change(marca(d,k),true);await settle();}
 assert.equal(fimDaBarra(d).conta,'7 anúncios · 3 selecionados');
 fimDaBarra(d).lixo.click();await settle();
 const dlg=()=>d.getElementById('anuncio-delete-dialog');
 assert.ok(dlg());assert.equal(dlg().querySelector('h2').textContent,'Excluir selecionados');
 const [conf]=e.posts('/api/anuncios-lixeira/excluir-varios');
 assert.deepEqual(conf.body,{ids:[k1,k2,k3],so_conferir:true});
 assert.equal(dlg().querySelector('[data-lst-lix-pergunta]').textContent,'Excluir 2 anúncios? Saem só do DaVinci; o anúncio na loja não muda.');
 assert.equal(dlg().querySelector('[data-lst-lix-vinculados]'),null,'nenhum vinculado entre os que saem');
 const tabela=[...dlg().querySelectorAll('.p2-lix-tabela tbody tr')].map(tr=>[...tr.children].map(td=>td.textContent));
 assert.deepEqual(tabela,[['MLB5556040565','atlas','vinculado — desvincule antes']]);
 assert.match(dlg().textContent,/Este não pode ser excluído e continua marcado/);
 dlg().querySelector('[data-lst-lix-excluir]').click();await settle(12);
 const real=e.posts('/api/anuncios-lixeira/excluir-varios')[1];
 assert.deepEqual(real.body.ids,[k2,k3],'só os que podem');assert.deepEqual(real.body.confirmados,[k2,k3]);
 assert.equal(dlg().querySelector('[data-lst-lix-resultado]').textContent,'2 anúncios saíram do DaVinci e foram para a lixeira. A loja não mudou.');
 assert.ok(e.posts('/api/erp-local/anuncios/releitura').length>=1,'a cópia é relida');
 await settle(12);
 assert.deepEqual(e.anuncios().includes('dg088-ci-a001-ci')||e.anuncios().includes('333'),false,'as que saíram somem');
 assert.ok(e.anuncios().includes('MLB5556040565'));
 assert.equal(marca(d,k1).checked,true,'a recusada continua marcada');
 assert.equal(e.cell('MLB5556040565','Situação').querySelector('[data-lst-nao-saiu]').textContent,'Não saiu: vinculado — desvincule antes');
 assert.equal(fimDaBarra(d).conta,'5 anúncios · 1 selecionado');
 // Desmarcar tira o motivo.
 e.change(marca(d,k1),false);await settle();
 assert.equal(e.cell('MLB5556040565','Situação').querySelector('[data-lst-nao-saiu]'),null);
 // O Atualizar seguinte (a cópia relida de novo) não as traz de volta.
 e.w.__anuTeste.reler();await settle(12);
 assert.equal(e.anuncios().includes('333'),false);
});
test('M-813: a frase dos vinculados, nenhum que possa sair, o teto de 1.000 e o DaVinci fora',async()=>{
 const e=await setup({filler:5}),{d,f}=e;await e.listings();
 const [k1,k2]=['MLB5556040565','22499563693'].map(f.key);
 f.lixDetalhe[k1]='vinculado';
 e.change(marca(d,k1),true);await settle();fimDaBarra(d).lixo.click();await settle();
 const dlg=()=>d.getElementById('anuncio-delete-dialog');
 assert.equal(dlg().querySelector('[data-lst-lix-vinculados]').textContent,'1 deles está vinculado: o DaVinci para de mandar estoque para ele.');
 dlg().querySelector('[data-dialog-close]').click();await settle();
 f.lixDetalhe[k2]='vinculado';e.change(marca(d,k2),true);await settle();fimDaBarra(d).lixo.click();await settle();
 assert.equal(dlg().querySelector('[data-lst-lix-pergunta]').textContent,'Excluir 2 anúncios? Saem só do DaVinci; o anúncio na loja não muda.');
 assert.equal(dlg().querySelector('[data-lst-lix-vinculados]').textContent,'2 deles estão vinculados: o DaVinci para de mandar estoque para eles.');
 dlg().querySelector('[data-dialog-close]').click();await settle();
 // Nenhum pode: a lista das recusas e só Fechar.
 f.lixRecusa[k1]=f.lixRecusa[k2]='vinculado — desvincule antes';
 fimDaBarra(d).lixo.click();await settle();
 assert.match(dlg().textContent,/Nenhum dos marcados pode ser excluído:/);assert.equal(dlg().querySelector('[data-lst-lix-excluir]'),null);
 dlg().querySelector('.form-footer [data-dialog-close]').click();await settle();
 // O DaVinci fora: a janela diz e oferece tentar de novo; nada saiu.
 f.lixFalha='O DaVinci não respondeu agora.';fimDaBarra(d).lixo.click();await settle();
 assert.match(dlg().textContent,/O DaVinci não respondeu agora\./);assert.ok(dlg().querySelector('[data-lst-lix-de-novo]'));
 dlg().querySelector('.p2-lix-fechar').click();await settle();
 // Mais de 1.000 marcados: o aviso e nenhum pedido.
 const antes=e.posts('/api/anuncios-lixeira/excluir-varios').length;
 e.w.__anuTeste.marcar(Array.from({length:1001},(_,i)=>`x|ml|${i}|`));await settle();
 assert.equal(fimDaBarra(d).conta,'12 anúncios · 1.003 selecionados');
 fimDaBarra(d).lixo.click();await settle();
 assert.equal(e.posts('/api/anuncios-lixeira/excluir-varios').length,antes);assert.equal(dlg(),null);
 assert.match(e.notice(),/Marque até 1\.000 anúncios por vez \(1\.003 marcados\)\. Nada foi excluído\./);
});
test('M-813: a Lixeira mostra os excluídos e Restaurar devolve o anúncio à lista',async()=>{
 const e=await setup(),{d,f}=e;await e.listings();
 const k=f.key('333');
 e.change(marca(d,k),true);await settle();fimDaBarra(d).lixo.click();await settle();
 d.querySelector('#anuncio-delete-dialog [data-lst-lix-excluir]').click();await settle(12);
 d.querySelector('#anuncio-delete-dialog .p2-lix-fechar').click();await settle(12);
 assert.equal(e.anuncios().includes('333'),false);
 fimDaBarra(d).lixeira.click();await settle(8);
 const dlg=()=>d.getElementById('anuncio-lixeira-dialog');
 assert.equal(dlg().querySelector('h2').textContent,'Lixeira dos anúncios');
 const linhas=[...dlg().querySelectorAll('.p2-lix-tabela tbody tr')].map(tr=>[...tr.children].slice(1).map(td=>td.textContent));
 assert.deepEqual(linhas,[['Shopee','Atlas','333','—','pel.sp','13/12/2026, 02:00','Eduardo']]);
 const rest=dlg().querySelector('[data-lst-lixeira-restaurar]');assert.equal(rest.disabled,true);
 e.change(dlg().querySelector('[data-lst-lixeira-item]'),true);await settle();
 assert.equal(rest.textContent,'Restaurar (1)');assert.equal(rest.disabled,false);
 rest.click();await settle(12);
 assert.deepEqual(e.posts('/api/anuncios-lixeira/restaurar-varios').map(c=>c.body),[{ids:['LX-333']}]);
 assert.equal(dlg().querySelector('[data-lst-lixeira-resultado]').textContent,'1 anúncio voltou ao DaVinci.');
 assert.ok(dlg().querySelector('[data-lst-lixeira-vazia]'),'a lixeira ficou vazia');
 await settle(12);
 assert.ok(e.anuncios().includes('333'),'a linha voltou à lista');
});

// ─── M-1113 (18/12/2026): o botão "Flex" depois do Atualizar e a janela que liga e desliga o Flex por tag ────────────
// O que GET /api/flex/tags responde (M-1112): .sp com 2 contas do ML e 8 lojas da Shopee, .cd com as 4 de mala do ML
// (esperando liberação). Só números, códigos e contagens.
const TAG_SP='11111111-1111-4111-8111-111111111111',TAG_CD='22222222-2222-4222-8222-222222222222';
const conta=(plataforma,nome,controla=true,porque=null)=>({store_id:randomUUID(),plataforma,conta:nome,controla,porque});
function flexTags({pode=true,sp={},cd={}}={}){
 const shopee=['atv','barbosa','fiore','jlas','mega','mini','victor mei','vita'];
 return {pode_mudar:pode,tags:[
  // Fora de ordem de propósito: a janela mostra em A–Z.
  {tag_id:TAG_SP,tag:'.sp',ligado:true,desligada_em:null,desligada_por:null,
   contas_por_plataforma:[{plataforma:'Mercado Livre',contas:['atlas','fiore']},{plataforma:'Shopee',contas:shopee}],
   contas:[conta('Mercado Livre','atlas'),conta('Mercado Livre','fiore'),...shopee.map(n=>conta('Shopee',n))],
   ligados:118,desligados_com_saldo:169,nao_autorizados:10,nao_autorizados_plataformas:['Mercado Livre'],religados_30d:3,andamento:null,...sp},
  {tag_id:TAG_CD,tag:'.cd',ligado:true,desligada_em:null,desligada_por:null,
   contas_por_plataforma:[{plataforma:'Mercado Livre',contas:['forpaper','kfa','marquezini','poofy']}],
   contas:['forpaper','kfa','marquezini','poofy'].map(n=>conta('Mercado Livre',n,false,'Espera liberação')),
   ligados:6756,desligados_com_saldo:0,nao_autorizados:0,nao_autorizados_plataformas:[],religados_30d:0,andamento:null,...cd},
 ]};
}
const codeFlexRapido=code.replace('const ANU_FLEX_RELER_MS=10000;','const ANU_FLEX_RELER_MS=25;');
async function setupFlex(opts={}){
 const f=fake(opts);f.flexTags=opts.flexTags===undefined?flexTags():opts.flexTags;
 const e=await setupCom(f,{codigo:opts.codigo||codeFlexRapido});await e.listings();
 e.janela=()=>e.d.getElementById('anu-flex');
 e.confirma=()=>e.d.getElementById('anu-flex-confirma');
 e.botaoFlex=()=>e.d.querySelector('#anuncios-bar [data-anu-flex]');
 e.linhas=()=>[...e.janela().querySelectorAll('tbody tr[data-anu-flex-linha]')].map(tr=>[...tr.children].map(td=>td.textContent.replace(/\s+/g,' ').trim()));
 e.chave=tag=>e.janela().querySelector(`[data-anu-flex-tag="${tag}"]`);
 e.gets=()=>f.calls.filter(c=>c.path==='/api/flex/tags'&&c.method==='GET');
 e.puts=()=>f.calls.filter(c=>c.path.startsWith('/api/flex/tags/')&&c.method==='PUT');
 return e;
}

test('M-1113: the "Flex" button comes right after Atualizar for whoever sees the Flex (GET /api/flex/tags), plain while every tag is on; nobody else sees it; Produto x Anúncio has no Flex button',async()=>{
 const sem=await setup();await sem.listings();
 assert.deepEqual(barraBotoes(sem.d),['Plataforma','Contas','Equipes','Layout','Excel','Atualizar'],'404 (não vê o Flex): sem o botão');
 assert.equal(sem.f.calls.filter(c=>c.path==='/api/flex/tags').length,1,'uma leitura só');
 const e=await setupFlex(),d=e.d;
 assert.deepEqual(barraBotoes(d),['Plataforma','Contas','Equipes','Layout','Excel','Atualizar','Flex']);
 const b=e.botaoFlex();
 assert.equal(b.previousElementSibling.querySelector?.('[data-atualizar-menu]')?.textContent.trim()??b.previousElementSibling.textContent.trim(),'Atualizar','logo depois do Atualizar');
 assert.ok(b.classList.contains('catalog-bar-button'));assert.equal(b.classList.contains('is-filtered'),false,'tudo ligado: botão claro');
 assert.equal(b.textContent,'Flex','sem contagem');
 assert.deepEqual(e.gets().map(c=>c.credentials),['same-origin']);
 // A Produto x Anúncio usa a mesma barra e não tem o botão.
 d.querySelector('[data-products-view=product_ads]').click();await settle();
 assert.equal(d.querySelector('[data-anu-flex]'),null);
 // De volta: o botão segue lá, sem ler de novo a cada desenho.
 d.querySelector('[data-products-view=listings]').click();await settle();
 assert.ok(e.botaoFlex());assert.equal(e.gets().length,1);
 // Com alguma tag desligada, cheio da cor do tema.
 const off=await setupFlex({flexTags:flexTags({cd:{ligado:false,desligada_em:'2026-12-18T23:30:00Z',desligada_por:'joana'}})});
 assert.ok(off.botaoFlex().classList.contains('is-filtered'));assert.equal(off.botaoFlex().textContent,'Flex');
});

test('M-1113: the Flex window — text on top, one row per tag in A–Z (Tag, Contas by platform, Na loja agora, Flex), lines with 0 hidden, thousands with a dot, the orange note for accounts the robot does not control, the footer, × and Fechar',async()=>{
 const e=await setupFlex(),d=e.d;
 e.botaoFlex().click();await settle();
 const j=e.janela();assert.ok(j,'a janela abriu');
 assert.equal(j.querySelector('h2').textContent,'Flex');
 assert.ok(j.classList.contains('pm-fin-dialog'),'o molde das janelas do Estoque');
 assert.equal(j.querySelector('.anu-flex-topo').textContent,'O Flex fica ligado em todo anúncio com saldo no armazém da conta. A cada 1 hora o sistema confere as lojas e liga de novo o que estiver desligado. Só desliga com saldo 0 ou quando a tag é desligada aqui.');
 assert.deepEqual([...j.querySelectorAll('thead th')].map(th=>th.textContent),['Tag','Contas','Na loja agora','Flex']);
 // Cada linha da célula é um bloco: o texto junta os blocos.
 assert.deepEqual(e.linhas(),[
  ['.cd','Mercado Livre: forpaper, kfa, marquezini, poofy','6.756 ligadosO sistema ainda não liga nem desliga pelo saldo nestas contas.','Ligado'],
  ['.sp','Mercado Livre: atlas, fioreShopee: atv, barbosa, fiore, jlas, mega, mini, victor mei, vita','118 ligados169 desligados com saldoligam na próxima varredura10 não autorizadoso Mercado Livre recusa ligar3 religados em 30 dias','Ligado'],
 ]);
 assert.deepEqual([...j.querySelector(`[data-anu-flex-linha="${TAG_SP}"]`).children[2].children].map(x=>x.firstChild.textContent),['118 ligados','169 desligados com saldo','10 não autorizados','3 religados em 30 dias']);
 const sp=j.querySelector(`[data-anu-flex-linha="${TAG_SP}"]`),cd=j.querySelector(`[data-anu-flex-linha="${TAG_CD}"]`);
 assert.deepEqual([...sp.children[1].children].map(x=>x.textContent),['Mercado Livre: atlas, fiore','Shopee: atv, barbosa, fiore, jlas, mega, mini, victor mei, vita'],'uma linha por plataforma');
 assert.ok(sp.querySelector('[data-anu-flex-com-saldo]').classList.contains('anu-flex-laranja'));
 assert.equal(sp.querySelector('[data-anu-flex-com-saldo] small').textContent,'ligam na próxima varredura');
 assert.ok(sp.querySelector('[data-anu-flex-nao-autorizados]').classList.contains('anu-flex-vermelho'));
 assert.ok(sp.querySelector('[data-anu-flex-religados]').classList.contains('anu-flex-cinza'));
 assert.equal(cd.querySelector('[data-anu-flex-com-saldo]'),null,'linha com 0 não aparece');assert.equal(cd.querySelector('[data-anu-flex-religados]'),null);
 assert.ok(cd.querySelector('[data-anu-flex-nao-controla]').classList.contains('anu-flex-laranja'));
 // As cores (o CSS de verdade não está no jsdom: as regras existem no bling-layout.css).
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
 for(const regra of ['.anu-flex-dialog .anu-flex-laranja{color:','.anu-flex-dialog .anu-flex-vermelho{color:','.anu-flex-dialog .anu-flex-cinza{color:','.anu-flex-confirma button.danger{'])assert.ok(css.includes(regra),regra);
 // Interruptor: o do cadastro (product-switch), ligado nas duas, solto para o administrador.
 assert.ok(e.chave(TAG_SP).closest('.product-switch'));assert.equal(e.chave(TAG_SP).checked,true);assert.equal(e.chave(TAG_SP).disabled,false);
 assert.equal(j.querySelector('.anu-flex-rodape').textContent,'As tags e contas vêm de Cadastros › Contas, coluna Flex. Só administrador liga ou desliga.');
 // Fecha pelo ×; abre de novo e fecha pelo "Fechar".
 j.querySelector('.pm-fin-x').click();await settle();assert.equal(e.janela(),null);
 e.botaoFlex().click();await settle();
 const fechar=[...e.janela().querySelectorAll('.form-footer button')].find(b=>b.textContent==='Fechar');assert.ok(fechar);fechar.click();await settle();assert.equal(e.janela(),null);
 // Sem trabalho rodando, não relê sozinha.
 const n=e.gets().length;await wait(80);assert.equal(e.gets().length,n);
});

test('M-1113: turning a tag off asks first (Voltar keeps it on and sends nothing), then the switch flips, the row shows "Desligando… N de M" re-read every 10 s while the window is open, "por FULANO em dd/mm às hh:mm", and the button fills with the theme color',async()=>{
 const e=await setupFlex(),d=e.d;
 let leituras=0;
 e.f.flexPut=(id,corpo)=>{
  assert.equal(id,TAG_SP);
  const t=flexTags({sp:{ligado:corpo.ligado,desligada_em:corpo.ligado?null:'2026-12-18T23:30:00Z',desligada_por:corpo.ligado?null:'joana',andamento:{id:7,acao:corpo.ligado?'ligar':'desligar',feitos:0,total:118}}});
  return [200,t];
 };
 e.botaoFlex().click();await settle();
 e.chave(TAG_SP).click();await settle();
 let c=e.confirma();assert.ok(c,'pergunta antes');
 assert.equal(c.querySelector('h2').textContent,'Desligar o Flex da tag .sp?');
 assert.deepEqual([...c.querySelectorAll('p')].map(p=>p.textContent),['O sistema desliga o Flex de 118 anúncios ligados nas contas:','Enquanto estiver desligado aqui, o sistema não liga de novo, e desliga outra vez se alguém ligar na conta.']);
 assert.deepEqual([...c.querySelectorAll('.anu-flex-contas li')].map(li=>li.textContent),['Mercado Livre: atlas, fiore','Shopee: atv, barbosa, fiore, jlas, mega, mini, victor mei, vita']);
 assert.deepEqual([...c.querySelectorAll('.form-footer button')].map(b=>[b.textContent,b.classList.contains('danger')]),[['Voltar',false],['Desligar o Flex da .sp',true]]);
 c.querySelector('[data-anu-flex-nao]').click();await settle();
 assert.equal(e.confirma(),null);assert.equal(e.chave(TAG_SP).checked,true,'Voltar: o interruptor volta');assert.equal(e.puts().length,0);
 // Agora confirma.
 e.chave(TAG_SP).click();await settle();e.confirma().querySelector('[data-anu-flex-sim]').click();await settle(12);
 assert.deepEqual(e.puts().map(c=>[c.path,c.body,c.credentials]),[[`/api/flex/tags/${TAG_SP}`,{ligado:false},'same-origin']]);
 assert.equal(e.chave(TAG_SP).checked,false);
 const linha=()=>e.janela().querySelector(`[data-anu-flex-linha="${TAG_SP}"]`);
 assert.equal(linha().querySelector('[data-anu-flex-andamento]').textContent,'Desligando… 0 de 118');
 assert.equal(linha().querySelector('[data-anu-flex-quem]').textContent,'por joana em 18/12 às 20:30');
 assert.equal(linha().querySelector('.product-switch small').textContent,'Desligado');
 assert.equal(linha().querySelector('[data-anu-flex-com-saldo] small').textContent,'ligam quando a tag for ligada');
 assert.ok(e.botaoFlex().classList.contains('is-filtered'),'o botão fica cheio da cor do tema');
 // Relê enquanto o trabalho roda (10 s na tela; aqui 25 ms) e para quando acaba.
 const antes=e.gets().length;
 e.f.flexTags=flexTags({sp:{ligado:false,desligada_em:'2026-12-18T23:30:00Z',desligada_por:'joana',andamento:{id:7,acao:'desligar',feitos:60,total:118}}});
 await wait(60);await settle();
 assert.ok(e.gets().length>antes,'releu');
 assert.equal(linha().querySelector('[data-anu-flex-andamento]').textContent,'Desligando… 60 de 118');
 e.f.flexTags=flexTags({sp:{ligado:false,desligada_em:'2026-12-18T23:30:00Z',desligada_por:'joana'}});
 await wait(60);await settle();
 assert.equal(linha().querySelector('[data-anu-flex-andamento]'),null,'acabou');
 leituras=e.gets().length;await wait(80);assert.equal(e.gets().length,leituras,'sem trabalho, para de reler');
 // Fechada a janela, nada mais é lido.
 e.janela().querySelector('.pm-fin-x').click();await settle();
 e.f.flexTags=flexTags({sp:{ligado:false,andamento:{id:8,acao:'desligar',feitos:1,total:2}}});
 leituras=e.gets().length;await wait(80);assert.equal(e.gets().length,leituras);
});

test('M-1113: turning a tag back on asks with its own text; a server error shows in the window and the window re-reads the server (the 503 already changed the tag there; the 403 did not)',async()=>{
 const e=await setupFlex({flexTags:flexTags({cd:{ligado:false,desligada_em:'2026-12-18T23:30:00Z',desligada_por:'joana',ligados:0}})}),d=e.d;
 // Revisão de 18/12/2026: no 503 a tag já mudou no servidor (o commit vem antes da fila) — a releitura mostra Ligado.
 e.f.flexPut=()=>{e.f.flexTags=flexTags();return [503,{detail:{code:'fila_indisponivel',detalhe:'o Flex da tag mudou, mas o trabalho na loja não começou; tente de novo em instantes'}}];};
 e.botaoFlex().click();await settle();
 assert.equal(e.chave(TAG_CD).checked,false);
 e.chave(TAG_CD).click();await settle();
 const c=e.confirma();
 assert.equal(c.querySelector('h2').textContent,'Ligar o Flex da tag .cd?');
 assert.deepEqual([...c.querySelectorAll('p')].map(p=>p.textContent),['O sistema liga de novo o Flex dos anúncios com saldo no .cd.']);
 assert.deepEqual([...c.querySelectorAll('.form-footer button')].map(b=>[b.textContent,b.classList.contains('danger')]),[['Voltar',false],['Ligar o Flex da .cd',false]]);
 const gets=e.gets().length;
 c.querySelector('[data-anu-flex-sim]').click();await settle(12);
 assert.deepEqual(e.puts().map(x=>x.body),[{ligado:true}]);
 const erro=e.janela().querySelector('[data-anu-flex-erro]');
 assert.equal(erro.hidden,false);assert.equal(erro.textContent,'o Flex da tag mudou, mas o trabalho na loja não começou; tente de novo em instantes');
 assert.equal(e.gets().length,gets+1,'releu GET /api/flex/tags');
 assert.equal(e.chave(TAG_CD).checked,true,'o que o servidor diz: a tag ficou ligada');
 assert.equal(e.botaoFlex().classList.contains('is-filtered'),false,'tudo ligado: o botão volta a ficar claro');
 // 403 (não é administrador): a frase da tela, e a releitura mostra a tag como estava.
 e.f.flexTags=flexTags({cd:{ligado:false,desligada_em:'2026-12-18T23:30:00Z',desligada_por:'joana',ligados:0}});
 e.janela().querySelector('.pm-fin-x').click();await settle();e.botaoFlex().click();await settle(12);
 e.f.flexPut=()=>[403,{detail:{code:'so_admin',detalhe:'só um administrador liga ou desliga o Flex'}}];
 e.chave(TAG_CD).click();await settle();e.confirma().querySelector('[data-anu-flex-sim]').click();await settle(12);
 assert.equal(e.janela().querySelector('[data-anu-flex-erro]').textContent,'Só administrador liga ou desliga o Flex.');
 assert.equal(e.chave(TAG_CD).checked,false,'o interruptor volta');
 // 409 (o desligamento ainda roda): a frase do servidor.
 e.f.flexPut=()=>[409,{detail:{code:'desligando',detalhe:'espere o desligamento terminar: o desligamento da tag ainda está rodando (a janela mostra o andamento)'}}];
 e.chave(TAG_CD).click();await settle();e.confirma().querySelector('[data-anu-flex-sim]').click();await settle(12);
 assert.match(e.janela().querySelector('[data-anu-flex-erro]').textContent,/^espere o desligamento terminar/);
 assert.equal(e.chave(TAG_CD).checked,false);
});

// ─── Revisão de 18/12/2026 da janela Flex ────────────────────────────────────────────────────────────────────────
test('Revisão 18/12: while the job has no total yet the row says just "Desligando…" (never "0 de 0")',async()=>{
 const e=await setupFlex({flexTags:flexTags({cd:{ligado:false,desligada_em:'2026-12-18T23:30:00Z',desligada_por:'joana',andamento:{id:9,acao:'desligar',feitos:0,total:0}}})});
 e.botaoFlex().click();await settle();
 const linha=e.janela().querySelector(`[data-anu-flex-linha="${TAG_CD}"]`);
 assert.equal(linha.querySelector('[data-anu-flex-andamento]').textContent,'Desligando…');
 e.f.flexTags=flexTags({cd:{ligado:false,desligada_em:'2026-12-18T23:30:00Z',desligada_por:'joana',andamento:{id:9,acao:'desligar',feitos:12,total:6756}}});
 await wait(60);await settle();
 assert.equal(e.janela().querySelector(`[data-anu-flex-linha="${TAG_CD}"] [data-anu-flex-andamento]`).textContent,'Desligando… 12 de 6.756');
});

test('Revisão 18/12: "N não voltaram" under the switch with "Tentar de novo" (PUT ligado=true, no question asked); only for whoever can change it; hidden while a job runs or the tag is off',async()=>{
 const e=await setupFlex({flexTags:flexTags({cd:{nao_voltaram:3}})});
 e.f.flexPut=(id,corpo)=>{assert.equal(id,TAG_CD);return [200,flexTags({cd:{andamento:{id:11,acao:'ligar',feitos:0,total:3}}})];};
 e.botaoFlex().click();await settle();
 const linha=()=>e.janela().querySelector(`[data-anu-flex-linha="${TAG_CD}"]`);
 const nv=linha().querySelector('[data-anu-flex-nao-voltaram]');
 assert.ok(nv.classList.contains('anu-flex-laranja'));
 assert.equal(nv.textContent.replace(/\s+/g,' ').trim(),'3 não voltaram Tentar de novo');
 assert.equal(e.janela().querySelector(`[data-anu-flex-linha="${TAG_SP}"] [data-anu-flex-nao-voltaram]`),null,'0: nada');
 const css=fs.readFileSync(path.join(assets,'bling-layout.css'),'utf8');
 assert.ok(css.includes('.anu-flex-dialog .anu-flex-link{'),'o link do tema');
 nv.querySelector('[data-anu-flex-tentar]').click();await settle(12);
 assert.equal(e.confirma(),null,'sem pergunta');
 assert.deepEqual(e.puts().map(c=>[c.path,c.body]),[[`/api/flex/tags/${TAG_CD}`,{ligado:true}]]);
 assert.equal(linha().querySelector('[data-anu-flex-andamento]').textContent,'Ligando… 0 de 3');
 assert.equal(linha().querySelector('[data-anu-flex-nao-voltaram]'),null,'com o trabalho rodando, o andamento');
 // Quem não pode mudar vê o número, sem o botão.
 const ver=await setupFlex({flexTags:flexTags({pode:false,cd:{nao_voltaram:1}})});
 ver.botaoFlex().click();await settle();
 const so=ver.janela().querySelector(`[data-anu-flex-linha="${TAG_CD}"] [data-anu-flex-nao-voltaram]`);
 assert.equal(so.textContent.trim(),'1 não voltou');assert.equal(so.querySelector('button'),null);
 // A tag desligada: não aparece (ainda não houve o Ligar).
 const off=await setupFlex({flexTags:flexTags({cd:{ligado:false,nao_voltaram:2}})});
 off.botaoFlex().click();await settle();
 assert.equal(off.janela().querySelector('[data-anu-flex-nao-voltaram]'),null);
});

test('Revisão 18/12: the Flex window does not need flex-tab.js (its own date: "por FULANO em dd/mm às hh:mm")',async()=>{
 const semFlexTab=codeFlexRapido.replace(fs.readFileSync(path.join(assets,'flex-tab.js'),'utf8'),'');
 assert.notEqual(semFlexTab,codeFlexRapido);
 const e=await setupFlex({codigo:semFlexTab,flexTags:flexTags({cd:{ligado:false,desligada_em:'2026-12-18T23:30:00Z',desligada_por:'joana'}})});
 assert.ok(!semFlexTab.includes('const fxData='),'sem o fxData do flex-tab.js');
 e.botaoFlex().click();await settle();
 assert.equal(e.janela().querySelector(`[data-anu-flex-linha="${TAG_CD}"] [data-anu-flex-quem]`).textContent,'por joana em 18/12 às 20:30');
});

test('M-1113: whoever is not an administrator sees the window with the switches locked and sends nothing',async()=>{
 const e=await setupFlex({flexTags:flexTags({pode:false})}),d=e.d;
 e.botaoFlex().click();await settle();
 for(const tag of [TAG_SP,TAG_CD]){
  const ch=e.chave(tag);assert.equal(ch.disabled,true);
  assert.equal(ch.closest('.product-switch').title,'Só administrador liga ou desliga');
  ch.click();await settle();
 }
 assert.equal(e.confirma(),null);assert.equal(e.puts().length,0);
 assert.match(e.janela().textContent,/Só administrador liga ou desliga\./);
});

// ─── M-1114 (18/12/2026): a sub-aba Logística › Flex › Anúncios Flex saiu; o link antigo abre o Estoque nos Anúncios ──
// O DaVinci (components/ErpTelas.vue) abre o quadro em /erp?embed=1&aba=anuncios#products, ou manda {tipo:
// 'erp-abrir-anuncios'} ao quadro já carregado. O Estoque abre na aba Anúncios (onde mora o botão Flex) e o ?aba= sai.
test('M-1114: ?aba=anuncios opens the Estoque on Anúncios and leaves the address; the erp-abrir-anuncios message from the frame does the same; other origins are ignored',async()=>{
 const f=fake();
 const e=await setupCom(f,{url:'http://127.0.0.1:8765/erp?embed=1&aba=anuncios#products'}),{d,w}=e;
 await settle(10);
 assert.equal(d.querySelector('#products-view-tabs .active').dataset.productsView,'listings','abriu nos Anúncios');
 assert.ok(e.lists().length>=1,'leu a lista dos anúncios');
 assert.equal(w.location.search,'?embed=1','o ?aba= saiu do endereço (um F5 não abre de novo)');
 assert.equal(w.location.hash,'#products');

 // Sem o ?aba=: abre como sempre (Produtos).
 const sem=await setupCom(fake());
 assert.equal(sem.d.querySelector('#products-view-tabs .active').dataset.productsView,'products');
 assert.equal(sem.lists().length,0);
 // A moldura manda abrir os Anúncios (o quadro já carregado): vai para a aba Anúncios.
 const msg=(origin)=>sem.w.dispatchEvent(new sem.w.MessageEvent('message',{data:{tipo:'erp-abrir-anuncios'},origin,source:sem.w}));
 msg('https://outro.exemplo.test');await settle(10);
 assert.equal(sem.d.querySelector('#products-view-tabs .active').dataset.productsView,'products','outra origem: nada');
 msg(sem.w.location.origin);await settle(10);
 assert.equal(sem.d.querySelector('#products-view-tabs .active').dataset.productsView,'listings');
 assert.ok(sem.lists().length>=1);
});
