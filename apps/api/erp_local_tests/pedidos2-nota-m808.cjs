// M-808 (11/12/2026, Prévia 146, 2 de 3, aprovada pelo dono): Pedidos › Pedidos ganha a coluna "Nota" no grupo Envio
// do Layout, depois de Impressão, com os botões XML e PDF da NF PRODUTO — os mesmos da Notas fiscais / Faturamento NF
// (o `nf_produto` do Pós Vendas do DaVinci, POST /api/notas-fiscais/pos-vendas/notas-produto, casando pelo número do
// pedido na plataforma). Dica: "NF produto 1355 · COMERCIAL NASCIMENTO · CNPJ 67.568.697/0001-72". Sem NF produto:
// "—". A NF embalagem não entra. Com as telas de verdade (os arquivos na ordem do index.html) num navegador de mentira
// (jsdom), como o pedidos2.cjs. A rota do DaVinci tem o teste dela: apps/api/tests/test_notas_produto_pedidos_m808.py.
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
// M-792: a porta da tela abre na subaba de entrada; os testes daqui são da lista: começam na subaba Pedidos.
const codeNaPedidos=code.replace("let pvSubaba=null;","let pvSubaba='pedidos';");
assert.notEqual(codeNaPedidos,code);
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=8)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,plain}=require('./pedidos2_dubles.cjs');
const ORIGEM='http://127.0.0.1:8765';
const ROTA='/api/notas-fiscais/pos-vendas/notas-produto';
const NOTA_ID='7b0c4c1e-0000-4000-8000-000000001355';
// A NF produto de dois pedidos da página: a do Mercado Livre com o XML guardado (XML e PDF) e a da Shopee só no
// espelho do Bling, casada pelo CPF (só XML). Os outros pedidos não têm NF produto.
const NOTAS={
 '2000016301250687':{nota_id:NOTA_ID,emitente:'COMERCIAL NASCIMENTO',cnpj:'67568697000172',numero:'1355',valor:1315.61,data_emissao:'2026-11-28 10:00:00',via:'xml',xml_guardado:true},
 '261130KQCTTCRB':{nota_id:'7b0c4c1e-0000-4000-8000-000000009748',emitente:'KFA COMERCIO VAREJISTA DE CALCADOS LTDA',cnpj:'12345678000190',numero:'9748',valor:3095,data_emissao:'2026-11-29 10:00:00',via:'cpf',xml_guardado:false},
};

// O número do Bling das linhas da página (pedidos2_dubles.cjs).
const BLING_DE={'2000016301250687':'310854','261130KQCTTCRB':'311299','2000019863142634':'311214'};
async function setup(opts={}){
 const dom=new JSDOM(html,{url:`${ORIGEM}/erp?embed=1#orders/store`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const r={notas:plain(opts.notas||NOTAS),erro:false,arquivo:null,porBling:{},semLeitura:[],semPorBling:new Set()};
 // Como o DaVinci: a nota de cada pedido também pelo número do Bling dele (`por_bling`).
 const porBling=numeros=>Object.fromEntries(numeros.filter(n=>r.notas[n]&&BLING_DE[n]&&!r.semPorBling.has(n)).map(n=>[BLING_DE[n],r.notas[n]]));
 const resposta=(status,data,blob='')=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data),blob:async()=>new w.Blob([blob])});
 const rotas=({u,method,body})=>{
  if(u.pathname===ROTA&&method==='POST')return r.erro?resposta(r.erro===true?403:r.erro,{detail:{code:'forbidden'}}):resposta(200,{pedidos:Object.fromEntries((body.numeros||[]).filter(n=>r.notas[n]).map(n=>[n,r.notas[n]])),por_bling:{...porBling(body.numeros||[]),...r.porBling},sem_leitura:r.semLeitura});
  const arq=u.pathname.match(/^\/api\/notas-fiscais\/pos-vendas\/nota\/([^/]+)\/(xml|pdf)$/);
  if(arq)return r.arquivo?resposta(...r.arquivo):resposta(200,{},arq[2]==='pdf'?'%PDF':'<nfe/>');
  return null;
 };
 const f=fake({rotas});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const downloads=[];w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};
 w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download);};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 for(const [k,v] of Object.entries(opts.guardado||{}))w.localStorage.setItem(k,v);
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(codeNaPedidos);
 await settle();
 const e={dom,w,d,f,r,downloads};
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 e.leituras=()=>e.calls(ROTA,'POST');
 e.headers=()=>[...d.querySelectorAll('table.pv-grid thead th:not(.pv-resto)')].map(th=>th.textContent.trim());
 e.row=n=>[...d.querySelectorAll('tr[data-pv-row]')].find(tr=>tr.dataset.pvRow.endsWith('|'+n));
 e.cell=(n,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return e.row(n).children[i];};
 e.css=el=>w.getComputedStyle(el);
 e.notice=()=>d.getElementById('notice').textContent;
 e.layout=()=>d.querySelector('[data-pv-menu-box="layout"]')||(d.querySelector('[data-pv-menu="layout"]').click(),d.querySelector('[data-pv-menu-box="layout"]'));
 e.ligar=async(key,on=true)=>{const c=e.layout().querySelector(`[data-pv-column="${key}"]`);c.checked=on;c.dispatchEvent(new w.Event('change',{bubbles:true}));await settle(12);};
 return e;
}

test('M-808: Layout › Envio has "Nota" right after Impressão, off at first (nothing read); turned on, ONE reading for the page with the marketplace numbers, and the column in the table after Impressão',async()=>{
 const e=await setup(),d=e.d;
 const grupo=[...e.layout().querySelectorAll('[data-pv-layout-row]')].map(r=>[r.dataset.pvLayoutRow,r.querySelector('input').checked]);
 const envio=grupo.map(([k])=>k);
 assert.equal(envio.indexOf('nota'),envio.indexOf('impressao')+1,'logo depois de Impressão');
 assert.equal(envio.indexOf('nota')+1,envio.indexOf('video_devolucao'),'a última do grupo Envio (o Vídeo devolução abre o Devolução: M-911)');
 assert.deepEqual(grupo.find(([k])=>k==='nota'),['nota',false],'começa desmarcada');
 assert.equal(e.layout().querySelector('[data-pv-layout-row="nota"]').textContent.includes('Nota'),true);
 assert.ok(!e.headers().includes('Nota'));assert.equal(e.leituras().length,0,'desligada, nada é lido');
 await e.ligar('impressao');await e.ligar('nota');
 const h=e.headers();assert.equal(h.indexOf('Nota'),h.indexOf('Impressão')+1);
 assert.equal(e.leituras().length,1);
 const [c]=e.leituras();assert.equal(c.credentials,'same-origin');
 // Os números do pedido NA PLATAFORMA (o Pedido marketplace), nunca o do sistema; a venda presencial (sem número na plataforma) fica fora.
 assert.ok(['2000019863142634','2000016301250687','261130KQCTTCRB','2611SEMNUMERO'].every(n=>c.body.numeros.includes(n)));
 assert.ok(!c.body.numeros.includes('310854')&&!c.body.numeros.includes('311299'));
 assert.deepEqual(c.body.numeros,[...c.body.numeros].sort(),'sem repetir, em ordem');
 assert.equal(e.css(d.querySelector('table.pv-grid col.pv-col-nota')).width,'112px');
});

test('M-808: the cell — XML and PDF (PDF only with the XML kept in DaVinci), the tip "NF produto N · emitente · CNPJ", "—" without NF produto; never the NF embalagem',async()=>{
 const e=await setup({guardado:{'erp.pedidos2.colunas':JSON.stringify({nota:true})}});
 assert.equal(e.leituras().length,1);
 const ml=e.cell('2000016301250687','Nota');
 assert.deepEqual([...ml.querySelectorAll('button[data-pv-nota]')].map(b=>[b.textContent,b.dataset.pvNota,b.className]),[['XML','xml','pv-selo'],['PDF','pdf','pv-selo']]);
 assert.equal(ml.title,'NF produto 1355 · COMERCIAL NASCIMENTO · CNPJ 67.568.697/0001-72');
 assert.equal([...ml.querySelectorAll('button')].some(b=>b.title),false,'a dica é a da célula, em qualquer ponto dela');
 assert.equal(ml.querySelector('[data-pv-nota="xml"]').getAttribute('aria-label'),'Baixar o XML da NF produto 1355');
 // Sem o XML guardado: só o XML. Casada pelo CPF: a dica diz, como a Notas fiscais.
 const sh=e.cell('261130KQCTTCRB','Nota');
 assert.deepEqual([...sh.querySelectorAll('button')].map(b=>b.textContent),['XML']);
 assert.equal(sh.title,'NF produto 9748 · KFA COMERCIO VAREJISTA DE CALCADOS LTDA · CNPJ 12.345.678/0001-90 · ≈ casada pelo CPF do destinatário');
 // Sem NF produto: "—", sem dica.
 const sem=e.cell('2000019863142634','Nota');assert.deepEqual([sem.textContent,sem.title,sem.querySelector('button')],['—','',null]);
 // O texto da célula é só o dos botões (nada da NF embalagem nem do valor).
 assert.equal(ml.textContent,'XMLPDF');
});

test('M-808: the buttons download the same files of Notas fiscais (GET …/nota/<id>/xml and /pdf), and a refusal says why; the click does not open the order',async()=>{
 const e=await setup({guardado:{'erp.pedidos2.colunas':JSON.stringify({nota:true})}}),d=e.d;
 const ml=()=>e.cell('2000016301250687','Nota');
 ml().querySelector('[data-pv-nota="xml"]').click();await settle(12);
 ml().querySelector('[data-pv-nota="pdf"]').click();await settle(12);
 assert.deepEqual(e.calls(`/api/notas-fiscais/pos-vendas/nota/${NOTA_ID}/xml`).map(c=>[c.method,c.credentials]),[['GET','same-origin']]);
 assert.deepEqual(e.calls(`/api/notas-fiscais/pos-vendas/nota/${NOTA_ID}/pdf`).map(c=>[c.method,c.credentials]),[['GET','same-origin']]);
 assert.deepEqual(e.downloads,['NF_1355.xml','DANFE_NF_1355.pdf']);
 assert.equal(e.panel?.(),undefined);assert.equal(d.getElementById('pv-painel')?.hidden??true,true,'o clique no botão não abre o painel do pedido');
 // O DaVinci recusa (o XML que o Bling não devolveu, o PDF sem o XML guardado): o motivo dele, em vermelho.
 e.r.arquivo=[502,{detail:{code:'xml_indisponivel',message:'XML indisponível'}}];
 ml().querySelector('[data-pv-nota="xml"]').click();await settle(12);
 assert.equal(e.notice(),'XML da nota 1355: XML indisponível');assert.ok(d.getElementById('notice').classList.contains('error'));
 e.r.arquivo=[403,{detail:{code:'pedido_de_outra_equipe'}}];
 ml().querySelector('[data-pv-nota="pdf"]').click();await settle(12);
 assert.equal(e.notice(),'PDF da nota 1355: pedido_de_outra_equipe');
 assert.equal(e.downloads.length,2,'recusado, nada baixa');
});

test('M-808: read again only when the page changes or on Atualizar (not on a redraw); without the permission or out of the air, "—" with the real reason in the tip, and after a failure it tries again by itself a minute later',async()=>{
 const e=await setup({guardado:{'erp.pedidos2.colunas':JSON.stringify({nota:true})}}),d=e.d;
 assert.equal(e.leituras().length,1);
 d.querySelector('[data-pv-menu="layout"]').click();await settle();d.querySelector('[data-pv-menu="layout"]').click();await settle();
 assert.equal(e.leituras().length,1,'redesenhar não lê de novo');
 e.r.notas={...e.r.notas,'2000019863142634':{...NOTAS['261130KQCTTCRB'],nota_id:'7b0c4c1e-0000-4000-8000-000000000001',numero:'77',via:'pedido'}};
 d.querySelector('[data-pv-refresh]').click();await settle(16);
 assert.equal(e.leituras().length,2,'o Atualizar lê de novo');
 assert.match(e.cell('2000019863142634','Nota').title,/^NF produto 77 · /);
 // Sem a permissão Notas fiscais "ver" no DaVinci (403) ou fora do ar: "—" e o motivo na dica.
 const x=await setup({guardado:{'erp.pedidos2.colunas':JSON.stringify({nota:true})}});
 x.r.erro=true;x.d.querySelector('[data-pv-refresh]').click();await settle(16);
 let c=x.cell('2000016301250687','Nota');assert.deepEqual([c.textContent,c.title],['—','Sem a permissão Notas fiscais "ver" no DaVinci.']);
 {// Sem a permissão, não insiste sozinha (só no Atualizar).
  const n=x.leituras().length,agora=x.w.Date.now;x.w.Date.now=()=>agora()+61000;
  try{x.d.querySelector('[data-pv-menu="layout"]').click();await settle(12);x.d.querySelector('[data-pv-menu="layout"]').click();await settle(12);}finally{x.w.Date.now=agora;}
  assert.equal(x.leituras().length,n);
 }
 x.r.erro=502;x.d.querySelector('[data-pv-refresh]').click();await settle(16);
 c=x.cell('2000016301250687','Nota');assert.deepEqual([c.textContent,c.title],['—','Não foi possível ler a nota agora. Clique em Atualizar para tentar de novo.']);
 // Depois da falha, um redesenho no mesmo minuto não lê; no minuto seguinte, lê de novo sozinho (sem o Atualizar).
 const antes=x.leituras().length;x.r.erro=false;
 x.d.querySelector('[data-pv-menu="layout"]').click();await settle(12);x.d.querySelector('[data-pv-menu="layout"]').click();await settle(12);
 assert.equal(x.leituras().length,antes);
 const agora=x.w.Date.now;x.w.Date.now=()=>agora()+61000;
 try{x.d.querySelector('[data-pv-menu="layout"]').click();await settle(16);}finally{x.w.Date.now=agora;}
 assert.equal(x.leituras().length,antes+1);
 assert.deepEqual([...x.cell('2000016301250687','Nota').querySelectorAll('button')].map(b=>b.textContent),['XML','PDF']);
 // Com a coluna desligada no Layout, nenhuma leitura a mais.
 const lidas=e.leituras().length;await e.ligar('nota',false);d.querySelector('[data-pv-refresh]').click();await settle(16);
 assert.equal(e.leituras().length,lidas);assert.ok(!e.headers().includes('Nota'));
});

test('M-808: the column is not in the Excel (buttons are screen only); 16/12/2026: who only consults has it only with Notas fiscais "ver", and the fence opens only its routes',async()=>{
 const e=await setup({guardado:{'erp.pedidos2.colunas':JSON.stringify({nota:true})}}),d=e.d;
 d.querySelector('[data-pv-excel]').click();await settle(12);
 const x=e.calls('/api/erp-local/store-sales/excel').at(-1).body;
 assert.equal(x.colunas.includes('nota'),false);
 const src=fs.readFileSync(path.join(assets,'pedidos2.js'),'utf8');
 const consulta=/const PV_CONSULTA=new Set\(\[([^\]]*)\]\)/.exec(src)[1];
 assert.match(consulta,/'nota'/,'nas colunas do Pedidos de consulta (16/12/2026)');
 assert.match(src,/\(key!=='nota'\|\|erpPessoa\?\.notas===true\)/,'só com Notas fiscais "ver"');
 assert.match(/const PV_SO_NA_TELA=new Set\(\[([^\]]*)\]\)/.exec(src)[1],/'nota'/);
 // A cerca do Pedidos de consulta (nivel.js) abre só as rotas da Nota, e só com Notas fiscais "ver".
 const nivel=fs.readFileSync(path.join(assets,'nivel.js'),'utf8');
 assert.match(nivel,/notas:me\?\.role==='admin'\|\|me\?\.permissions\?\.notas_fiscais\?\.view===true/);
 assert.match(nivel,/const erpRotaDeNota=\(c,metodo\)=>erpPessoa\?\.pedidos===true&&erpPessoa\?\.notas===true&&/);
});

test('M-808 (revisão): the note of the Bling order of the row comes first (por_bling); a marketplace number of more than one Bling order (reenvio) is not in `pedidos`, so each row keeps its own; an order whose shipping was not read says so',async()=>{
 const e=await setup({guardado:{'erp.pedidos2.colunas':JSON.stringify({nota:true})}});
 assert.equal(e.leituras().length,1);
 // O DaVinci mandou a nota do pedido do Bling 311214 (o 2000019863142634) só em por_bling.
 e.r.porBling={'311214':{...NOTAS['2000016301250687'],nota_id:'7b0c4c1e-0000-4000-8000-000000002020',numero:'2020'}};
 // E a do 310854 em por_bling é OUTRA que a do número na plataforma: vale a do pedido do Bling da linha.
 e.r.porBling['310854']={...NOTAS['2000016301250687'],nota_id:'7b0c4c1e-0000-4000-8000-000000002021',numero:'2021'};
 // O 2000019863142634 sem nota pelo número na plataforma e o 261130KQCTTCRB com: o 2611SEMNUMERO (sem número do
 // Bling) fica no número na plataforma; o envio do Forpaper "não lido" não conta, porque tem nota.
 e.r.semLeitura=['2000019863142634','2611SEMNUMERO'];
 e.d.querySelector('[data-pv-refresh]').click();await settle(16);
 assert.match(e.cell('2000019863142634','Nota').title,/^NF produto 2020 · /,'com nota, o sem_leitura não conta');
 assert.match(e.cell('2000016301250687','Nota').title,/^NF produto 2021 · /);
 assert.match(e.cell('261130KQCTTCRB','Nota').title,/^NF produto 9748 · /);
 // O reenvio que ainda não saiu: a linha tem o número do Bling e o DaVinci não mandou nota para ele; a do número na
 // plataforma (de outro pedido do Bling) não vale para ela.
 e.r.semPorBling=new Set(['261130KQCTTCRB']);e.d.querySelector('[data-pv-refresh]').click();await settle(16);
 assert.deepEqual([e.cell('261130KQCTTCRB','Nota').textContent,e.cell('261130KQCTTCRB','Nota').querySelector('button')],['—',null]);
 const sem=e.cell('2611SEMNUMERO','Nota');
 assert.deepEqual([sem.textContent,sem.title],['—','Envio longe dos outros pedidos desta página: a nota não foi lida. Filtre por período para ver.']);
 assert.ok(e.leituras().at(-1).body.numeros.includes('2000016301250687'),'manda os números na plataforma');
});
