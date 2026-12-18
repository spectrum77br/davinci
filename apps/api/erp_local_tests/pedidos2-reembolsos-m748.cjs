// M-748, M-750, M-751 e M-752 (Prévia 142, Partes C, E, F e G, aprovadas pelo dono em 11/12/2026): a subaba
// Reembolsos da tela Pedidos do ERP com as telas de verdade (os arquivos na ordem do index.html) num navegador de
// mentira (jsdom), como o pedidos2-manutencao-m694.cjs. A lista, a busca, os filtros, o Layout, as páginas e o
// Excel são da tela; o que grava (Incluir, lixeira, Gerar conta, Estornar) é do DaVinci
// (routers/pedido_reembolsos.py, test_reembolsos_m748_m751.py): aqui, o que a tela manda e o que ela mostra.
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
const realCss=['style.css','bling-layout.css'].map(f=>fs.readFileSync(path.join(assets,f),'utf8')).join('\n');
const doms=new Set();
afterEach(()=>{for(const dom of doms)dom.window.close();doms.clear();});
const settle=async(n=10)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake,VENDAS,OPCOES,NOMES}=require('./pedidos2_dubles.cjs');
const ORIGEM='http://127.0.0.1:8765',ROTA='/api/pedidos-venda/reembolsos';
const plain=v=>JSON.parse(JSON.stringify(v));
const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data),blob:async()=>new Blob([])});
const ADMIN={id:'u-adm',name:'adm',role:'admin',status:'active',permissions:{},stock_tags:[],erp:true,erp_movimentacao:false};
// M-1015 (17/12/2026): quem tem a linha Pedidos dos grupos também tem a Manutenção (pedidos_manutencao; o /me:
// erp_manutencao), como os grupos depois da migração 0687.
const SO_PEDIDOS={id:'u-ped',name:'so pedidos',role:'user',status:'active',permissions:{erp_pedidos:{view:true},pedidos_manutencao:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,erp_manutencao:true,colunas:{}};
// 11/12/2026: uma pessoa de equipe de venda (o Pedidos dos grupos com a permissão Reembolso "ver" e "editar").
// O portão da tela (nivel.js) só deixa sair o DELETE de um reembolso pelo id (uuid), como os do DaVinci.
const NOVO_ID=n=>`00000000-0000-4000-8000-00000000000${n}`;
const EQUIPE={...SO_PEDIDOS,id:'u-eq',name:'londres',permissions:{erp_pedidos:{view:true},pedidos_manutencao:{view:true},reembolso:{view:true,edit:true}},sales_teams:[101]};
// M-833: a Situação no lugar do Tipo (as 5 do DaVinci, em A–Z; a tela acrescenta "— (sem situação)").
const SITUACOES=[{id:83953,nome:'Entregue'},{id:84677,nome:'Manutenção'},{id:83956,nome:'Perdimento'},{id:83960,nome:'Problemas'},{id:545902,nome:'Resolvido'}];
const item=(id,o)=>({id,centro_id:null,centro:null,pedido:null,pedido_interno:null,conta:null,plataforma:null,situacao_id:null,situacao:null,valor:null,observacoes:null,chamado:null,data:'2026-12-11',antigo:false,estado:'gerar',contas:'Gerar conta',contas_dica:'',conta_de:null,conta_vencimento:null,...o});
// Na ordem do DaVinci (Data ↓): um novo a pagar, um novo a receber, um com conta aberta, um antigo Finalizado com
// Chamado (sem situação; o tipo antigo no começo da Observação), um antigo interno (sem pedido do marketplace, sem
// centro e sem situação) e um sem valor.
const ITENS=[
 item('r1',{centro:'Mala',pedido:'2000016301250687',conta:'marquezini',plataforma:'Mercado Livre',situacao_id:84677,situacao:'Manutenção',valor:-1234.56,observacoes:'pix do cliente',contas_dica:'Valor negativo: clique para gerar em Contas › Pagar'}),
 item('r2',{centro:'Celular',pedido:'261130KQCTTCRB',conta:'vortan',plataforma:'Shopee',situacao_id:83953,situacao:'Entregue',valor:30,data:'2026-12-10',contas_dica:'Valor positivo: clique para gerar em Contas › Receber'}),
 item('r3',{centro:'Mala',pedido:'2000019863142634',conta:'forpaper',plataforma:'Mercado Livre',situacao_id:84677,situacao:'Manutenção',valor:-80,data:'2026-12-09',estado:'pagar',contas:'A pagar',conta_de:'Oficina Silva',conta_vencimento:'2026-12-15',contas_dica:'Oficina Silva · vencimento 15/12/2026 · clique para estornar'}),
 item('r4',{centro:'Mala',pedido:'2611070MEUH6DQQ',conta:'atlas',plataforma:'Shopee',valor:-45.9,chamado:'4455',observacoes:'Manutenção · troca da roda',data:'2026-11-20',antigo:true,estado:'finalizado',contas:'Finalizado',contas_dica:'Reembolso antigo: já foi pago ou recebido (não estorna)'}),
 item('r5',{pedido_interno:'205660518-77',conta:'Loja 205660518',valor:-10,data:'2026-11-02',antigo:true,estado:'antigo',contas:'—',contas_dica:'Reembolso antigo: não gera conta'}),
 item('r6',{centro:'Celular',pedido:'PO-029-1',conta:'Temu 205925390',plataforma:null,situacao_id:83953,situacao:'Entregue',data:'2026-10-30',estado:'sem_valor',contas:'—',contas_dica:'Sem valor: não gera conta'}),
];
const FORNECEDORES=[{id:'f-1',nome:'Oficina Silva',tipo_pessoa:'PJ',documento:'11222333000181',com_dados_de_pagamento:true},{id:'f-2',nome:'Zé do Frete',tipo_pessoa:'PF',documento:'',com_dados_de_pagamento:false}];
// A coluna Reembolso da lista de Pedidos (a soma com sinal): negativa no 310854 e positiva no 2611SEMNUMERO.
const SOMAS={'310854':{valor:-70,n:2,pedido_bling:'310854',pedido_marketplace:'2000016301250687'},'2611SEMNUMERO':{valor:15,n:1,pedido_bling:null,pedido_marketplace:'2611SEMNUMERO'}};

async function setup(opts={}){
 const me=opts.me||ADMIN,busca=opts.busca||'?embed=1';
 const dom=new JSDOM(html.replace('<body>','<body data-erp-portao="1" class="embedded">'),{url:`${ORIGEM}/erp${busca}#orders/store`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const r={itens:plain(opts.itens||ITENS),fornecedores:plain(FORNECEDORES),doPedido:{},incluir:null,conta:null,lote:null,listaResp:null,seq:0};
 const rotas=({u,method,body})=>{
  const p=u.pathname;
  if(p==='/api/auth/me')return resposta(200,me);
  if(p==='/api/pedidos-consulta/lista')return resposta(200,{items:VENDAS,total:VENDAS.length,offset:0,limit:50,situations:NOMES,opcoes:OPCOES});
  if(!p.startsWith(ROTA)||p==='/api/pedidos-venda/reembolso')return null;
  if(p===ROTA&&method==='GET')return r.listaResp?resposta(...r.listaResp):resposta(200,{itens:r.itens,situacoes:SITUACOES,pode_editar:true,...(opts.pode||{})});
  if(p===`${ROTA}/fornecedores`)return resposta(200,{fornecedores:r.fornecedores});
  if(p===`${ROTA}/pedido`){
   const numero=u.searchParams.get('numero'),itens=r.itens.filter(i=>i.pedido===numero);
   if(r.doPedido[numero]===403)return resposta(403,{detail:{code:'pedido_de_outra_equipe',mensagem:'Este pedido é de uma loja de outra equipe.'}});
   if(r.doPedido[numero]===404)return resposta(404,{detail:{code:'pedido_nao_encontrado',mensagem:'Pedido não encontrado: confira o número.'}});
   return resposta(200,{pedido:{numero:'310854',pedido:numero,conta:'marquezini',plataforma:r.doPedido.plataforma===undefined?'Mercado Livre':r.doPedido.plataforma,recebe_de:r.doPedido.recebe_de===undefined?'Mercado Livre':r.doPedido.recebe_de,documento_do_cliente:r.doPedido.documento_do_cliente??null,data:'2026-11-27'},centros:r.doPedido.centros||[{id:'c-mala',nome:'Mala'}],situacoes:SITUACOES,itens,soma:Math.round(itens.reduce((n,i)=>n+(i.valor||0),0)*100)/100,...(opts.pode||{})});
  }
  if(p===ROTA&&method==='POST'){
   if(r.incluir)return resposta(...r.incluir);
   const sit=SITUACOES.find(t=>t.id===body.situacao_id)||null,valor=Number(String(body.valor).replace(/\./g,'').replace(',','.'));
   const novo=item(opts.novoId?opts.novoId(++r.seq):`n${++r.seq}`,{centro:'Mala',pedido:body.pedido,conta:'marquezini',plataforma:'Mercado Livre',situacao_id:sit?.id??null,situacao:sit?.nome??null,valor,observacoes:body.observacoes,contas_dica:'Valor negativo: clique para gerar em Contas › Pagar'});
   // 15/12/2026: com a `conta` no corpo, o DaVinci grava o reembolso e a conta juntos e diz o que fez no `aviso`.
   if(body.conta&&(valor<0||r.doPedido.recebe_de!==null)){
    const pagar=valor<0,de=pagar?(body.conta.fornecedor_novo||r.fornecedores.find(f=>f.id===body.conta.agente_id)?.nome):'Mercado Livre';
    Object.assign(novo,{estado:pagar?'pagar':'receber',contas:pagar?'A pagar':'A receber',conta_de:de,conta_vencimento:body.conta.vencimento,contas_dica:`${de} · vencimento ${body.conta.vencimento} · clique para estornar`});
    r.itens.unshift(novo);return resposta(201,{...novo,aviso:`Reembolso incluído: R$ ${Math.abs(valor).toFixed(2).replace('.',',')} em Contas › ${pagar?'Pagar':'Receber'} para ${de}, vencimento ${body.conta.vencimento.split('-').reverse().join('/')}`});
   }
   r.itens.unshift(novo);return resposta(201,{...novo,aviso:'Reembolso incluído sem conta a receber: a plataforma deste pedido não está em Cadastros › Financeiro › Parceiro.'});
  }
  if(p===`${ROTA}/excluir-varios`){
   if(r.lote)return resposta(...r.lote);
   const fora=body.ids.filter(id=>['gerar','sem_valor','antigo'].includes(r.itens.find(i=>i.id===id)?.estado));
   const recusados=body.ids.filter(id=>!fora.includes(id)).map(id=>({id,nome:id,motivo:r.itens.find(i=>i.id===id)?.estado==='finalizado'?'Já foi paga ou recebida: não pode ser excluída.':'Tem conta aberta: estorne a conta antes.'}));
   r.itens=r.itens.filter(i=>!fora.includes(i.id));return resposta(200,{excluidos:fora,recusados,notas:[]});
  }
  const conta=p.match(/^\/api\/pedidos-venda\/reembolsos\/([^/]+)\/conta$/);
  if(conta){
   const i=r.itens.find(x=>x.id===conta[1]);
   if(method==='DELETE'){Object.assign(i,{estado:'gerar',contas:'Gerar conta',conta_de:null,conta_vencimento:null});return resposta(200,{item:i});}
   if(r.conta)return resposta(...r.conta);
   const pagar=i.valor<0,de=pagar?(body.fornecedor_novo||r.fornecedores.find(f=>f.id===body.agente_id)?.nome):i.plataforma;
   Object.assign(i,{estado:pagar?'pagar':'receber',contas:pagar?'A pagar':'A receber',conta_de:de,conta_vencimento:body.vencimento});
   return resposta(201,{item:i,aviso:`R$ ${Math.abs(i.valor).toFixed(2).replace('.',',')} em Contas › ${pagar?'Pagar':'Receber'} para ${de}, vencimento ${body.vencimento.split('-').reverse().join('/')}`});
  }
  const um=p.match(/^\/api\/pedidos-venda\/reembolsos\/([^/]+)$/);
  if(um&&method==='DELETE'){r.itens=r.itens.filter(i=>i.id!==um[1]);return resposta(204,{});}
  return null;
 };
 const f=fake({rotas,reembolso:opts.somas||SOMAS});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const downloads=[];w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{};
 w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download);};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 let pai=null;
 if(opts.davinci){pai=new JSDOM('<!doctype html><html><body></body></html>',{url:`${ORIGEM}/erp-pedidos`});doms.add(pai);Object.defineProperty(w,'parent',{value:pai.window,configurable:true});}
 // O Excel: guarda o que a tela manda para o xlsxWorkbook (a planilha em si é do xlsx.js).
 w.eval(code+';window.__pr={janela:()=>prJanela,barrados:()=>erpBarrados,subaba:()=>pvSubaba,hoje:()=>localDay(),trocar:n=>pvTrocarSubaba(n),planilhas:[]};{const feito=xlsxWorkbook;xlsxWorkbook=function(folha,cabeca,corpo,o){window.__pr.planilhas.push({folha,cabeca,corpo,o});return feito(folha,cabeca,corpo,o);};}');
 await settle();
 const e={dom,w,d,f,r,downloads,pai:pai?.window||null};
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 e.subabas=()=>[...d.querySelectorAll('#pv-subabas [data-pv-subaba]')].map(b=>`${b.textContent}${b.classList.contains('active')?'*':''}`);
 e.entrar=async()=>{d.querySelector('[data-pv-subaba="reembolsos"]').click();await settle();};
 e.headers=()=>[...d.querySelectorAll('table[data-pr-grid] thead th:not(.pv-resto):not(.pv-pick)')].map(th=>th.textContent.trim());
 e.ids=()=>[...d.querySelectorAll('tr[data-pr-linha]')].map(tr=>tr.dataset.prLinha);
 e.row=id=>d.querySelector(`tr[data-pr-linha="${id}"]`);
 e.cell=(id,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return [...e.row(id).querySelectorAll('td:not(.pv-pick):not(.pv-resto)')][i];};
 e.texto=(id,label)=>e.cell(id,label).textContent.trim();
 e.css=el=>w.getComputedStyle(el);
 e.notice=()=>d.getElementById('notice').textContent;
 e.contagem=()=>d.querySelector('[data-pr-contagem]').textContent;
 e.click=async sel=>{(typeof sel==='string'?d.querySelector(sel):sel).click();await settle();};
 e.change=async(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));await settle();};
 e.type=async(el,value)=>{el.focus();el.value=value;el.dispatchEvent(new w.Event('input',{bubbles:true}));await settle();};
 e.pick=async(id,on=true)=>e.change(d.querySelector(`[data-pr-pick="${id}"]`),on);
 e.janela=id=>d.getElementById(id);
 e.campo=(j,nome)=>j.querySelector(`[data-pr-campo="${nome}"]`);
 e.erro=j=>{const b=j.querySelector('.p2-dialog-error');return b&&!b.hidden?b.textContent:'';};
 // 15/12/2026: o caminho da equipe — a coluna Reembolso da lista de Pedidos abre a janela do pedido.
 e.pelaLista=async n=>{const aba=d.querySelector('[data-pv-subaba="pedidos"]');if(aba&&!aba.classList.contains('active'))await e.click(aba);await e.click(e.listaRow(n).querySelector('td.pv-reembolso-celula button'));return e.janela('pr-pedido');};
 e.poe=async(j,nome,valor)=>{const el=e.campo(j,nome);assert.ok(el,'campo à vista: '+nome);if(el.tagName==='SELECT'||el.type==='date'){el.value=valor;await e.change(el);}else await e.type(el,valor);};
 e.rotulos=j=>[...j.querySelectorAll('[data-pr-bloco="incluir"] .pr-campo>span')].map(s=>s.textContent);
 // Cada Incluir vem depois de a pessoa ler o aviso; `dupla` são dois cliques sem dar tempo.
 let passou=0;const agora=w.Date.now.bind(w.Date);w.Date.now=()=>agora()+passou;
 e.passa=async ms=>{passou+=ms;};
 e.ir=async j=>{passou+=1000;j.querySelector('[data-pr-ir]').click();await settle();};
 e.dupla=async j=>{await e.ir(j);j.querySelector('[data-pr-ir]').click();await settle();};
 e.mensagem=async(data,source=e.pai,origin=ORIGEM)=>{const ev=new w.Event('message');Object.defineProperties(ev,{data:{value:data},source:{value:source},origin:{value:origin}});w.dispatchEvent(ev);await settle();};
 e.listaRow=n=>[...d.querySelectorAll('tr[data-pv-row]')].find(tr=>tr.dataset.pvRow.endsWith('|'+n));
 return e;
}

test('M-748 item 1 + M-792: Reembolsos is the last subtab (Gerente | Manutenção | Pedidos | Reembolsos; the screen opens on Gerente), only for the whole Pedidos; entering reads the list once from DaVinci and nothing of Pedidos; the bar follows the others',async()=>{
 const e=await setup(),d=e.d;
 assert.deepEqual(e.subabas(),['Gerente*','Devolução','Logística','Manutenção','Pedidos','Reembolsos']);
 assert.equal(e.calls(ROTA).length,0,'só lê ao entrar');
 const antes=e.f.calls.length;await e.entrar();
 assert.deepEqual(e.subabas(),['Gerente','Devolução','Logística','Manutenção','Pedidos','Reembolsos*']);
 assert.deepEqual(e.f.calls.slice(antes).map(c=>[c.method,c.path,c.credentials]),[['GET',ROTA,'same-origin']]);
 assert.equal(d.getElementById('pv-bar'),null);assert.equal(d.querySelector('tr[data-pv-row]'),null);
 assert.equal(d.querySelector('[data-pv-reembolsos]').firstElementChild,d.getElementById('pv-subabas'));
 const barra=d.getElementById('pr-bar');assert.equal(d.getElementById('pv-subabas').nextElementSibling,barra);
 // Buscar, Centro de custo, Situação (M-833), Layout, Excel, Atualizar, + Incluir; no fim, a lixeira e a contagem.
 assert.ok(barra.querySelector('.catalog-bar-search input[data-pr-busca]'));
 assert.deepEqual([...barra.querySelectorAll('button')].map(b=>b.textContent.trim()||b.getAttribute('aria-label')),['Centro de custo','Situação','Layout','Excel','Atualizar','+ Incluir','Excluir os reembolsos marcados']);
 assert.ok(barra.querySelector('[data-pr-incluir]').classList.contains('catalog-bar-primary'));
 assert.equal(barra.querySelector('.catalog-bar-end').firstElementChild,barra.querySelector('[data-pr-lixeira]'));
 assert.equal(barra.querySelector('[data-pr-lixeira]').disabled,true,'sem marcados');
 assert.equal(e.contagem(),'6 reembolsos · 0 selecionados');
 // Voltar e entrar de novo lê de novo (como a Manutenção); o Pedidos de consulta não tem a subaba.
 await e.click('[data-pv-subaba="pedidos"]');await e.entrar();assert.equal(e.calls(ROTA).length,2);
 // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador: o Pedidos de consulta sem o Gerente (até 12/12, Gerente* na frente);
 // abre na Manutenção, a 1ª subaba dele.
 const c=await setup({me:SO_PEDIDOS});
 assert.deepEqual(c.subabas(),['Manutenção*','Pedidos']);
 c.w.__pr.trocar('reembolsos');await settle();assert.equal(c.w.__pr.subaba(),'manutencao','a que a pessoa não tem não faz nada');assert.equal(c.calls(ROTA).length,0);
});

test('M-748 itens 2 e 3 (M-833): the columns Centro de custo | Pedido | Situação | Valor | Contas | Observações, in the DaVinci order; the signed Valor red or green; the Pedido tip says account and date; the internal order explains itself; Chamado goes into Observações',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 assert.deepEqual(e.headers(),['Centro de custo','Pedido','Situação','Valor','Contas','Observações']);
 assert.doesNotMatch(d.querySelector('[data-pv-reembolsos]').textContent,/Tipo/,'M-833: nenhum "Tipo" na subaba');
 assert.deepEqual(e.ids(),['r1','r2','r3','r4','r5','r6'],'a ordem do DaVinci (Data ↓)');
 const v1=e.cell('r1','Valor').querySelector('.pr-valor'),v2=e.cell('r2','Valor').querySelector('.pr-valor');
 assert.deepEqual([v1.textContent,v1.className,e.css(v1).color],['-1.234,56','pr-valor is-neg','rgb(220, 38, 38)']);
 assert.deepEqual([v2.textContent,v2.className,e.css(v2).color],['30,00','pr-valor is-pos','rgb(22, 163, 74)']);
 assert.equal(e.texto('r6','Valor'),'—');assert.ok(e.cell('r1','Valor').classList.contains('pv-right'));
 // Pedido: o número do marketplace com o copiar; a dica diz a conta e a data.
 const p=e.cell('r1','Pedido');
 assert.equal(p.querySelector('.pv-num').textContent,'2000016301250687');assert.equal(p.querySelector('.pv-num').title,'marquezini · 11/12/2026 · clique para abrir os reembolsos do pedido');
 assert.equal(p.querySelector('[data-copy]').dataset.copy,'2000016301250687');
 // M-1050 (Prévia 185): o símbolo da plataforma (a linha traz o nome, "Mercado Livre") antes do nº, filho da .pv-pedido.
 assert.ok(p.querySelector('.pv-pedido>.store-mark+.pv-num'));assert.ok(p.querySelector('.store-mark svg image'),'o símbolo do ML (imagem)');
 // O interno: "—" com o motivo; o número antigo do sistema não aparece em lugar nenhum.
 const interno=e.cell('r5','Pedido');assert.equal(interno.querySelector('.store-mark'),null,'o interno sem símbolo');
 assert.equal(interno.textContent,'—');assert.equal(interno.title,'Pedido interno (conta Loja 205660518): o número antigo não tem pedido do marketplace · 02/11/2026');
 assert.doesNotMatch(d.querySelector('table[data-pr-grid]').outerHTML,/205660518-77/);
 assert.deepEqual([e.texto('r5','Centro de custo'),e.texto('r5','Situação'),e.texto('r4','Situação'),e.texto('r1','Situação')],['—','—','—','Manutenção']);
 // Observações: "Chamado <nº>" e o texto.
 assert.equal(e.texto('r4','Observações'),'Chamado 4455 · Manutenção · troca da roda');assert.equal(e.texto('r1','Observações'),'pix do cliente');assert.equal(e.texto('r5','Observações'),'—');
 // Contas é só texto: "Gerar conta" e "A pagar" agem no clique (parecem texto); o resto não tem botão.
 const gerar=e.cell('r1','Contas').querySelector('button.pv-link[data-pr-gerar="r1"]');
 assert.deepEqual([gerar.textContent,gerar.title],['Gerar conta','Valor negativo: clique para gerar em Contas › Pagar']);
 const aberta=e.cell('r3','Contas').querySelector('button.pv-link[data-pr-estornar="r3"]');
 assert.deepEqual([aberta.textContent,aberta.title],['A pagar','Oficina Silva · vencimento 15/12/2026 · clique para estornar']);
 for(const [id,texto,dica] of [['r4','Finalizado','Reembolso antigo: já foi pago ou recebido (não estorna)'],['r5','—','Reembolso antigo: não gera conta'],['r6','—','Sem valor: não gera conta']]){
  const c=e.cell(id,'Contas');assert.deepEqual([c.textContent,c.title,c.querySelector('button')],[texto,dica,null],id);
 }
});

test('M-748 item 2 (M-833): Buscar looks at everything the row shows; Centro de custo and Situação are boxes with Marcar todas · Limpar, "Sem …" last and the count on the button',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 const busca=()=>d.querySelector('[data-pr-busca]');
 for(const [q,ids] of [['vortan',['r2']],['10/12/2026',['r2']],['261130',['r2']],['1.234,56',['r1']],['chamado 4455',['r4']],['finalizado',['r4']],['MANUTENCAO',['r1','r3','r4']],['celular entregue',['r2','r6']],['205660518-77',[]]]){
  await e.type(busca(),q);assert.deepEqual(e.ids(),ids,q);
 }
 assert.equal(e.contagem(),'0 reembolsos · 0 selecionados');assert.match(d.querySelector('tr.pv-vazio').textContent,/Nenhum reembolso com estes filtros/);
 await e.type(busca(),'');assert.equal(e.ids().length,6);
 // (a Conta e a Data, colunas do Layout, também entram; o número antigo do sistema, não.)
 await e.click('[data-pr-menu="centro"]');
 const caixa=d.querySelector('[data-pr-menu-box="centro"]');
 assert.deepEqual([...caixa.querySelectorAll('.catalog-bar-menu-head button')].map(b=>b.textContent),['Marcar todas','Limpar']);
 assert.deepEqual([...caixa.querySelectorAll('label')].map(l=>l.textContent),['Celular','Mala','Sem centro de custo']);
 await e.change(d.querySelector('[data-pr-opcao="centro"][value="Mala"]'),true);
 assert.deepEqual(e.ids(),['r1','r3','r4']);assert.equal(d.querySelector('[data-pr-menu="centro"]').textContent,'Centro de custo (1)');
 assert.ok(d.querySelector('[data-pr-menu="centro"]').classList.contains('is-filtered'));assert.ok(d.querySelector('[data-pr-menu-box="centro"]'),'o menu segue aberto');
 await e.change(d.querySelector('[data-pr-opcao="centro"][value=""]'),true);
 assert.deepEqual(e.ids(),['r1','r3','r4','r5']);assert.equal(d.querySelector('[data-pr-menu="centro"]').textContent,'Centro de custo (2)');
 // A Situação soma com o Centro; as opções vêm do DaVinci e das linhas, com "—" no fim.
 await e.click('[data-pr-menu="situacao"]');
 assert.equal(d.querySelector('[data-pr-menu-box="centro"]'),null,'um menu por vez');
 assert.deepEqual([...d.querySelectorAll('[data-pr-menu-box="situacao"] label')].map(l=>l.textContent),['Entregue','Manutenção','Perdimento','Problemas','Resolvido','—']);
 await e.change(d.querySelector('[data-pr-opcao="situacao"][value=""]'),true);assert.deepEqual(e.ids(),['r4','r5']);
 await e.click('[data-pr-todas="situacao"]');assert.deepEqual(e.ids(),['r1','r3','r4','r5']);assert.equal(d.querySelector('[data-pr-menu="situacao"]').textContent,'Situação (6)');
 await e.click('[data-pr-nenhuma="situacao"]');await e.click('[data-pr-menu="centro"]');await e.click('[data-pr-nenhuma="centro"]');
 assert.equal(e.ids().length,6);assert.equal(d.querySelector('[data-pr-menu="centro"]').textContent,'Centro de custo');
});

test('M-748 item 2: Layout has every column in the owner order with Data and Conta off; the choice stays in this browser; pages of 100 with Anterior and Próxima; the header box marks the page',async()=>{
 const muitos=Array.from({length:205},(_,n)=>item(`m${n}`,{centro:'Mala',pedido:`P${String(n).padStart(4,'0')}`,conta:'marquezini',situacao_id:84677,situacao:'Manutenção',valor:-(n+1)}));
 const e=await setup({itens:muitos}),d=e.d;await e.entrar();
 await e.click('[data-pr-menu="layout"]');
 assert.deepEqual([...d.querySelectorAll('[data-pr-layout-linha]')].map(l=>[l.textContent.trim(),l.querySelector('input').checked]),
  [['Centro de custo',true],['Pedido',true],['Situação',true],['Valor',true],['Contas',true],['Observações',true],['Data',false],['Conta',false]]);
 assert.ok(d.querySelector('[data-pr-layout-linha="data"] [data-pr-ordem="data"]'),'arrasta como as outras');
 await e.change(d.querySelector('[data-pr-coluna="data"]'),true);await e.change(d.querySelector('[data-pr-coluna="conta"]'),true);
 assert.deepEqual(e.headers().slice(-2),['Data','Conta']);assert.equal(e.texto('m0','Data'),'11/12/2026');assert.equal(e.texto('m0','Conta'),'marquezini');
 assert.deepEqual(JSON.parse(e.w.localStorage.getItem('erp.pedidos2.reembolsos.colunas')).data,true);
 await e.change(d.querySelector('[data-pr-coluna="observacoes"]'),false);assert.equal(e.headers().includes('Observações'),false);
 await e.click('[data-pr-menu="layout"]');
 // Páginas de 100.
 const pager=()=>d.querySelector('.pv-pager');
 assert.equal(e.ids().length,100);assert.equal(pager().querySelector('span').textContent,'1–100 de 205');
 assert.deepEqual([...pager().querySelectorAll('button')].map(b=>[b.textContent,b.disabled]),[['Anterior',true],['Próxima',false]]);
 // A caixa do cabeçalho marca a página; a contagem soma as marcadas de todas as páginas.
 await e.change(d.querySelector('[data-pr-pick-todos]'),true);assert.equal(e.contagem(),'205 reembolsos · 100 selecionados×');
 await e.click('[data-pr-pagina="1"]');await e.click('[data-pr-pagina="1"]');
 assert.equal(pager().querySelector('span').textContent,'201–205 de 205');assert.deepEqual(e.ids(),['m200','m201','m202','m203','m204']);
 assert.equal(d.querySelector('[data-pr-pick-todos]').checked,false);await e.pick('m204');assert.equal(e.contagem(),'205 reembolsos · 101 selecionados×');
 await e.click('[data-pr-picks-limpar]');assert.equal(e.contagem(),'205 reembolsos · 0 selecionados');
 // A busca volta à primeira página.
 await e.type(d.querySelector('[data-pr-busca]'),'P00');assert.equal(pager().querySelector('span').textContent,'1–100 de 100');
});

test('M-748 item 2: the Excel takes the marked rows or, without them, the filtered list, in the Layout columns; Valor as a number and empty cells empty',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 await e.click('[data-pr-excel]');
 const tudo=e.w.__pr.planilhas.at(-1);
 assert.deepEqual(plain([tudo.folha,tudo.cabeca]),['Reembolsos',['Centro de custo','Pedido','Situação','Valor','Contas','Observações']]);
 assert.equal(tudo.corpo.length,6);
 assert.deepEqual(plain(tudo.corpo[0]),['Mala','2000016301250687','Manutenção',-1234.56,'Gerar conta','pix do cliente']);
 assert.deepEqual(plain(tudo.corpo[4]),[null,null,null,-10,null,null],'vazio é célula vazia, nunca "—"');
 assert.deepEqual(plain(tudo.o.money),[3]);assert.match(e.downloads.at(-1),/^reembolsos-\d{4}-\d{2}-\d{2}\.xlsx$/);
 // Filtrada: só as do filtro. Marcadas: só elas, mesmo fora do filtro de agora.
 await e.type(d.querySelector('[data-pr-busca]'),'mala');await e.click('[data-pr-excel]');
 assert.deepEqual(plain(e.w.__pr.planilhas.at(-1).corpo.map(l=>l[1])),['2000016301250687','2000019863142634','2611070MEUH6DQQ']);
 await e.pick('r4');await e.type(d.querySelector('[data-pr-busca]'),'');await e.click('[data-pr-excel]');
 assert.deepEqual(plain(e.w.__pr.planilhas.at(-1).corpo),[['Mala','2611070MEUH6DQQ',null,-45.9,'Finalizado','Chamado 4455 · Manutenção · troca da roda']]);
});

test('M-748 item 4 (15/12): + Incluir asks only the Pedido and opens the window of the order on the single form; an order DaVinci does not find stays in the small window with the reason',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 await e.click('[data-pr-incluir]');
 const j=e.janela('pr-incluir');
 assert.equal(j.querySelector('h2').textContent,'Incluir reembolso');
 assert.deepEqual([...j.querySelectorAll('.pr-campo>span')].map(s=>s.textContent),['Pedido *']);
 assert.deepEqual([...j.querySelectorAll('.form-footer button')].map(b=>b.textContent),['Cancelar','Continuar']);
 // Sem o pedido: a janela diz, sem chamar o DaVinci.
 await e.ir(j);assert.equal(e.erro(j),'Digite o número do pedido.');assert.equal(e.calls(`${ROTA}/pedido`).length,0);
 e.r.doPedido['NAOTEM']=404;await e.type(e.campo(j,'pedido'),'NAOTEM');await e.ir(j);
 assert.equal(e.erro(j),'Pedido não encontrado: confira o número.');assert.equal(e.janela('pr-incluir'),j);assert.equal(e.campo(j,'pedido').value,'NAOTEM');
 await e.type(e.campo(j,'pedido'),' 2000016301250687 ');await e.ir(j);
 assert.equal(e.janela('pr-incluir'),null);
 const p=e.janela('pr-pedido');
 assert.deepEqual(e.calls(`${ROTA}/pedido`,'GET').map(c=>c.params.numero),['NAOTEM','2000016301250687'],'lido uma vez só');
 assert.equal(p.querySelector('h2').textContent,'Reembolsos do pedido 2000016301250687');
 // M-1050: o título com o símbolo da plataforma; o aria-label com o nome + o nº.
 assert.ok(p.querySelector('h2 .store-mark'));assert.equal(p.getAttribute('aria-label'),'Reembolsos do pedido Mercado Livre 2000016301250687');
 assert.equal(d.activeElement,e.campo(p,'valor'),'pronto para digitar o Valor');
 assert.equal(e.calls(ROTA,'POST').length,0);
});

// 15/12/2026 (Eduardo): "hoje aparece um campo antes, para preencher o valor e observação e depois a informação que
// aparece no contas a pagar, preciso que coloque em uma tabela pro pessoal só, porque hoje eles não estão colocando as
// informações necessárias para ir para os contas a pagar".
test('15/12: the single form — value, due date, reason and who receives (PIX or bank), all required at once; what is missing is said in one sentence and nothing is sent; DaVinci gets the reimbursement and the account in one call; its refusal keeps what was typed',async()=>{
 const e=await setup({me:EQUIPE,pode:{pode_editar:true,pode_conta:false},novoId:NOVO_ID}),d=e.d;
 const j=await e.pelaLista('2000016301250687');
 assert.deepEqual(e.rotulos(j),['Valor *','Vencimento *','Centro de custo','Observações *','Nome de quem recebe *','CPF ou CNPJ *','Forma *','Chave PIX *']);
 assert.equal(e.campo(j,'agente'),null,'a equipe digita: sem a lista do cadastro');
 assert.equal(e.campo(j,'vencimento').value,e.w.__pr.hoje(),'hoje');assert.equal(e.campo(j,'sentido'),null,'o sinal do Valor decide');assert.doesNotMatch(j.textContent,/O dinheiro/);
 assert.equal(e.campo(j,'valor').getAttribute('inputmode'),null,'o teclado de número do iPhone não tem o menos');
 assert.doesNotMatch(j.textContent,/Agora não|a janela pede a conta/);
 await e.ir(j);
 assert.equal(e.erro(j),'Falta preencher: Valor, Observações, Nome de quem recebe, CPF ou CNPJ, Chave PIX.');
 assert.equal(d.activeElement,e.campo(j,'valor'),'o foco no primeiro que falta');
 await e.poe(j,'valor','-50,00');await e.poe(j,'observacoes',' veio quebrado ');await e.poe(j,'nome',' Cliente Exemplo ');await e.poe(j,'documento','529.982.247-25');
 await e.ir(j);assert.equal(e.erro(j),'Falta preencher: Chave PIX.');assert.equal(e.calls(ROTA,'POST').length,0);
 // Transferência: banco, agência e conta no lugar da chave; o resto digitado continua.
 await e.poe(j,'forma_pagamento','transferencia');
 assert.equal(e.erro(j),'');assert.deepEqual(e.rotulos(j).slice(-5),['CPF ou CNPJ *','Forma *','Banco *','Agência *','Conta *']);
 assert.deepEqual(['valor','observacoes','nome','documento'].map(k=>e.campo(j,k).value),['-50,00',' veio quebrado ',' Cliente Exemplo ','529.982.247-25']);
 await e.ir(j);assert.equal(e.erro(j),'Falta preencher: Banco, Agência, Conta.');
 await e.poe(j,'banco','Banco X');await e.poe(j,'agencia','0001');await e.poe(j,'conta','12345-6');await e.poe(j,'vencimento','2026-12-20');
 // A recusa do DaVinci fica na janela, com tudo o que foi digitado.
 const celular='CPF inválido: este número parece um celular. Confira e digite o CPF ou o CNPJ.';
 e.r.incluir=[422,{detail:{code:'cpf_invalido',mensagem:celular}}];e.campo(j,'valor').focus();await e.ir(j);
 assert.equal(e.erro(j),celular);assert.equal(d.activeElement,e.campo(j,'documento'),'o cursor vai para o CPF');
 assert.deepEqual([e.campo(j,'documento').selectionStart,e.campo(j,'documento').selectionEnd],[0,14],'todo marcado: digitar troca o número inteiro');assert.deepEqual(['valor','banco','conta','vencimento'].map(k=>e.campo(j,k).value),['-50,00','Banco X','12345-6','2026-12-20']);
 e.r.incluir=null;const somas=e.calls(ROTA,'POST').length;await e.ir(j);
 assert.equal(e.calls(ROTA,'POST').length,somas+1);
 assert.deepEqual(e.calls(ROTA,'POST').at(-1).body,{pedido:'2000016301250687',situacao_id:null,valor:'-50,00',observacoes:'veio quebrado',centro_custo_id:null,
  conta:{vencimento:'2026-12-20',fornecedor_novo:'Cliente Exemplo',pagamento:{tipo_pessoa:'PF',documento:'529.982.247-25',forma_pagamento:'transferencia',banco:'Banco X',agencia:'0001',conta:'12345-6'}}},'uma chamada só, com o Tipo pelo tamanho do documento');
 assert.equal(e.calls(`${ROTA}/${NOVO_ID(1)}/conta`).length,0);
 assert.equal(j.querySelector('[data-pr-feito]').textContent,'Reembolso incluído: R$ 50,00 em Contas › Pagar para Cliente Exemplo, vencimento 20/12/2026');
 assert.equal(j.querySelector('[data-pr-sub]').textContent,'2 reembolsos · o novo que não foi pago pode ser estornado');
 // O formulário volta vazio; a linha nova "A pagar", só texto, com quem corrige na dica; a equipe não a estorna.
 assert.deepEqual(['valor','observacoes','nome','documento','chave_pix'].map(k=>e.campo(j,k).value),['','','','','']);
 const nova=j.querySelector('.pr-tabela tbody tr');assert.equal(nova.children[2].textContent,'A pagar');assert.equal(nova.children[2].querySelector('button'),null);assert.equal(nova.children[4].textContent,'');
 assert.match(nova.children[2].title||nova.children[2].getAttribute('data-pv-tip')||nova.children[2].outerHTML,/Cliente Exemplo · vencimento 2026-12-20 · para corrigir, peça a um administrador/);
 assert.deepEqual(plain(e.w.__pr.barrados()),[]);
 // Só com conta aberta: a frase de cima diz o que fazer para corrigir (a equipe pede; quem tem a conta estorna).
 const so=[item(NOVO_ID(2),{centro:'Celular',pedido:'261130KQCTTCRB',valor:-5,estado:'pagar',contas:'A pagar'})];
 await e.click(j.querySelector('[data-pr-cancelar]'));e.r.itens=plain(so);
 assert.equal((await e.pelaLista('261130KQCTTCRB')).querySelector('[data-pr-sub]').textContent,'1 reembolso · para corrigir, peça a um administrador');
 const a=await setup({itens:so});assert.equal((await a.pelaLista('261130KQCTTCRB')).querySelector('[data-pr-sub]').textContent,'1 reembolso · para desfazer, estorne a conta antes');
});

// 15/12/2026 (Eduardo, sobre o campo "O dinheiro"): "esse aqui sai porque e so colocar - 50 para pagar, e 50 quando e receber".
test('15/12: the sign of the Valor decides — with the minus someone is paid (a CNPJ goes as company), without it the platform pays and there is no one to fill in; the window says which while typing, in the same field; a platform without a Cliente goes in without an account',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 await e.click('[data-pr-pedido="2000016301250687"]');
 const j=e.janela('pr-pedido'),dica=()=>e.campo(j,'valor').closest('.pr-campo').querySelector('small').textContent,valor=e.campo(j,'valor');
 assert.equal(dica(),'-50 para pagar · 50 para receber');assert.equal(valor.placeholder,'-50,00');assert.ok(e.campo(j,'nome'),'sem valor, quem recebe à vista');
 // Só o menos ainda não é um valor; com o número, o lado aparece e o campo é o mesmo.
 await e.poe(j,'valor','-');assert.equal(dica(),'-50 para pagar · 50 para receber');assert.ok(e.campo(j,'nome'));
 await e.ir(j);assert.equal(e.erro(j),'Falta preencher: Valor, Observações, Nome de quem recebe, CPF ou CNPJ, Chave PIX.');
 const v=e.campo(j,'valor');
 await e.poe(j,'valor','R$ -1.500,00');assert.equal(dica(),'A pagar');assert.ok(e.campo(j,'valor').closest('.pr-campo.is-paga'));
 await e.poe(j,'observacoes','x');await e.poe(j,'nome','Oficina Nova');await e.poe(j,'documento','11.222.333/0001-81');await e.poe(j,'chave_pix','o@exemplo.com');await e.ir(j);
 const corpo=e.calls(ROTA,'POST').at(-1).body;assert.equal(corpo.valor,'-1.500,00');assert.equal(corpo.conta.pagamento.tipo_pessoa,'PJ');assert.equal(corpo.conta.pagamento.chave_pix,'o@exemplo.com');
 assert.equal(dica(),'-50 para pagar · 50 para receber','o formulário volta ao começo');assert.ok(e.campo(j,'nome'));
 // Sem o menos: some quem recebe; diz de quem é a conta a receber e como pagar.
 const w=e.campo(j,'valor');w.focus();await e.poe(j,'valor','30,00');
 assert.equal(dica(),'A receber');assert.ok(w.closest('.pr-campo.is-recebe:not(.is-paga)'));assert.equal(e.campo(j,'valor'),w,'o mesmo campo');assert.equal(d.activeElement,w);
 assert.deepEqual(e.rotulos(j),['Valor *','Vencimento *','Centro de custo','Observações *']);
 assert.equal(j.querySelector('[data-pr-recebe]').textContent,'A conta vai para Contas › Receber, de Mercado Livre. Para pagar a alguém, ponha o menos no valor.');
 // Pôr e tirar o menos troca o lado sem perder o resto; a lista do cadastro volta com as opções.
 await e.poe(j,'observacoes','a plataforma devolveu');
 await e.poe(j,'valor','-30,00');assert.equal(j.querySelector('[data-pr-recebe]'),null);assert.equal(e.campo(j,'agente').options.length,3);
 await e.poe(j,'valor','30,00');assert.equal(e.campo(j,'observacoes').value,'a plataforma devolveu');
 const antes=e.calls(ROTA,'POST').length;await e.ir(j);
 assert.equal(e.calls(ROTA,'POST').length,antes+1);
 assert.deepEqual(e.calls(ROTA,'POST').at(-1).body,{pedido:'2000016301250687',situacao_id:null,valor:'30,00',observacoes:'a plataforma devolveu',centro_custo_id:null,conta:{vencimento:e.w.__pr.hoje()}});
 assert.match(j.querySelector('[data-pr-feito]').textContent,/^Reembolso incluído: R\$ 30,00 em Contas › Receber para Mercado Livre/);
 await e.click(j.querySelector('[data-pr-cancelar]'));
 // A plataforma sem Cliente no cadastro: a tela avisa antes e a resposta diz depois.
 e.r.doPedido.recebe_de=null;await e.click('[data-pr-pedido="261130KQCTTCRB"]');
 const s=e.janela('pr-pedido');await e.poe(s,'valor','5');
 assert.match(s.querySelector('[data-pr-recebe]').textContent,/o reembolso entra sem conta a receber\. Para pagar a alguém, ponha o menos no valor\.$/);
 await e.poe(s,'observacoes','x');await e.ir(s);
 assert.match(s.querySelector('[data-pr-feito]').textContent,/^Reembolso incluído sem conta a receber/);
});

test('15/12: the forgotten minus — with who receives filled in, a value without it is not sent and nothing typed disappears; the dash a phone types in place of the minus is the minus; cleared, it goes in as money to receive',async()=>{
 const e=await setup({me:EQUIPE,pode:{pode_editar:true,pode_conta:false},novoId:NOVO_ID});
 const j=await e.pelaLista('2000016301250687'),n=()=>e.calls(ROTA,'POST').length;
 const quem=async()=>{await e.poe(j,'nome','Cliente Exemplo');await e.poe(j,'documento','529.982.247-25');await e.poe(j,'chave_pix','c@exemplo.com');};
 await quem();await e.poe(j,'observacoes','x');await e.poe(j,'valor','50,00');
 assert.equal(e.campo(j,'chave_pix').value,'c@exemplo.com','quem recebe continua à vista');
 await e.ir(j);
 assert.equal(n(),0);assert.equal(e.erro(j),'O valor está sem o menos, mas quem recebe está preenchido. Para pagar, digite -50,00. Para receber, apague os dados de quem recebe.');
 assert.equal(e.d.activeElement,e.campo(j,'valor'));
 // Posto o menos, o aviso sai na hora.
 await e.poe(j,'valor','-50,00');assert.equal(e.erro(j),'');assert.equal(n(),0);
 for(const [k,digitado] of ['–50,00','- 50,00','−50,00','r $ ‑ 50,00'].entries()){
  if(k){await quem();await e.poe(j,'observacoes','x');}
  await e.poe(j,'valor',digitado);await e.ir(j);
  assert.equal(n(),k+1,digitado);assert.equal(e.calls(ROTA,'POST').at(-1).body.valor,'-50,00',digitado);assert.equal(e.calls(ROTA,'POST').at(-1).body.conta.fornecedor_novo,'Cliente Exemplo');
 }
 // Era mesmo para receber: ao sair do campo apagado, a tela já diz para onde vai, e aí envia sem quem recebe.
 const apaga=async k=>{await e.poe(j,k,'');const el=e.campo(j,k);if(el)await e.change(el);};
 await quem();await e.poe(j,'observacoes','x');await e.poe(j,'valor','+50');await e.ir(j);assert.equal(n(),4);assert.match(e.erro(j),/sem o menos/);
 for(const k of ['nome','documento'])await apaga(k);
 assert.ok(e.campo(j,'chave_pix'),'ainda falta apagar a chave');e.campo(j,'chave_pix').focus();await apaga('chave_pix');
 assert.match(j.querySelector('[data-pr-recebe]').textContent,/^A conta vai para Contas › Receber/);assert.doesNotMatch(j.querySelector('[data-pr-bloco]').textContent,/Contas › Pagar/);
 assert.equal(e.erro(j),'');assert.equal(e.d.activeElement,e.campo(j,'valor'),'o campo em uso sumiu: o foco vai para o Valor');
 await e.ir(j);assert.equal(n(),5);const b=e.calls(ROTA,'POST').at(-1).body;assert.equal(b.valor,'50');assert.deepEqual(Object.keys(b.conta),['vencimento']);
 // Apagado e Enter sem sair do campo: a tela ainda mostrava quem recebe; primeiro diz, e só o outro clique manda.
 await e.poe(j,'nome','Maria');await e.poe(j,'observacoes','x');await e.poe(j,'valor','50');await e.poe(j,'nome','');assert.ok(e.campo(j,'nome'));
 await e.ir(j);assert.equal(n(),5);assert.equal(e.erro(j),'Sem o menos, o valor é a receber. Se é isso mesmo, clique em Incluir de novo.');assert.ok(j.querySelector('[data-pr-recebe]'));
 await e.ir(j);assert.equal(n(),6);assert.equal(e.calls(ROTA,'POST').at(-1).body.valor,'50');
});

test('15/12: the forgotten minus, field by field — any one of who receives holds the send, in PIX and in bank, and so does a supplier of the registry; changing the Forma keeps the block and the focus, and the bank typed before going back to PIX does not hold',async()=>{
 const um=async(me,campos,forma)=>{
  const e=await setup(me);let j;
  if(me.me)j=await e.pelaLista('2000016301250687');else{await e.entrar();await e.click('[data-pr-pedido="2000016301250687"]');j=e.janela('pr-pedido');}
  if(forma){await e.poe(j,'forma_pagamento',forma);assert.equal(e.d.activeElement,e.campo(j,'forma_pagamento'));}
  for(const [k,v] of campos)await e.poe(j,k,v);
  await e.poe(j,'observacoes','x');await e.poe(j,'valor','50');await e.ir(j);
  assert.equal(e.calls(ROTA,'POST').length,0,campos.join());assert.match(e.erro(j),/^O valor está sem o menos, mas quem recebe está preenchido\. Para pagar, digite -50\./,campos.join());
  return [e,j];
 };
 const equipe={me:EQUIPE,pode:{pode_editar:true,pode_conta:false},novoId:NOVO_ID};
 for(const c of [['nome','Maria'],['documento','529.982.247-25'],['chave_pix','c@exemplo.com']])await um(equipe,[c]);
 for(const c of [['banco','Banco X'],['agencia','0001'],['conta','12345-6']])await um(equipe,[c],'transferencia');
 // O fornecedor do cadastro: com os dados prontos e sem eles.
 for(const f of ['f-1','f-2']){
  const [e,j]=await um({},[['agente',f]]);
  // De volta a "Digitar os dados de quem recebe": nada mais a pagar, e a tela diz que é a receber antes de enviar.
  await e.poe(j,'agente','');assert.ok(j.querySelector('[data-pr-recebe]'));assert.equal(e.campo(j,'agente'),null);assert.equal(e.erro(j),'');
 }
 const [e,j]=await um(equipe,[['banco','Banco X']],'transferencia');
 await e.poe(j,'forma_pagamento','pix');assert.ok(e.campo(j,'chave_pix'),'o bloco fica');assert.equal(e.d.activeElement,e.campo(j,'forma_pagamento'));
 await e.ir(j);assert.equal(e.calls(ROTA,'POST').length,0);assert.ok(j.querySelector('[data-pr-recebe]'));
 await e.ir(j);assert.equal(e.calls(ROTA,'POST').length,1);assert.equal(e.calls(ROTA,'POST')[0].body.valor,'50');
 assert.match(realCss,/\.pr-campo\.is-paga small\{font-weight:600;color:rgb\(220,38,38\)\}/);assert.match(realCss,/\.pr-campo\.is-recebe small\{font-weight:600;color:rgb\(22,163,74\)\}/);
});

test('15/12: whoever has the account also picks a supplier of the registry in the same form — with payment data there is nothing else to type, without them it completes; the list arriving late does not take the place of who is typing',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 await e.click('[data-pr-pedido="2000016301250687"]');
 const j=e.janela('pr-pedido');
 assert.equal(e.calls(`${ROTA}/fornecedores`,'GET').length,1);
 assert.deepEqual([...e.campo(j,'agente').children].map(o=>o.tagName==='OPTGROUP'?[o.label,[...o.children].map(x=>x.textContent)]:o.textContent),
  ['Digitar os dados de quem recebe',['Com dados de pagamento',['Oficina Silva']],['Sem dados de pagamento: completar',['Zé do Frete']]]);
 await e.poe(j,'valor','-80');await e.poe(j,'observacoes','conserto');
 await e.poe(j,'agente','f-1');
 assert.deepEqual(e.rotulos(j).slice(-1),['Parceiro']);assert.equal(j.querySelector('[data-pr-do-cadastro]').textContent,'Os dados de pagamento são os do cadastro.');
 await e.poe(j,'agente','f-2');
 assert.deepEqual(e.rotulos(j).slice(-4),['Parceiro','CPF ou CNPJ *','Forma *','Chave PIX *']);
 await e.ir(j);assert.equal(e.erro(j),'Falta preencher: CPF ou CNPJ, Chave PIX.');
 await e.poe(j,'documento','529.982.247-25');await e.poe(j,'chave_pix','ze@exemplo.com');await e.ir(j);
 assert.deepEqual(e.calls(ROTA,'POST').at(-1).body.conta,{vencimento:e.w.__pr.hoje(),agente_id:'f-2',pagamento:{tipo_pessoa:'PF',documento:'529.982.247-25',forma_pagamento:'pix',chave_pix:'ze@exemplo.com'}});
 assert.equal(e.calls(`${ROTA}/fornecedores`,'GET').length,2,'o cadastro lido de novo');assert.equal(e.campo(j,'agente').value,'');
 await e.poe(j,'valor','-10');await e.poe(j,'observacoes','x');await e.poe(j,'agente','f-1');await e.ir(j);
 assert.deepEqual(e.calls(ROTA,'POST').at(-1).body.conta,{vencimento:e.w.__pr.hoje(),agente_id:'f-1'});
 await e.click(j.querySelector('[data-pr-cancelar]'));
 // A lista que chega depois só troca as opções: o campo em que a pessoa está digitando é o mesmo.
 let soltar;const real=e.w.fetch;e.w.fetch=(u,o)=>String(u).endsWith('/fornecedores')?new Promise(r=>{soltar=()=>r(real(u,o));}):real(u,o);
 await e.click('[data-pr-pedido="2000016301250687"]');
 const k=e.janela('pr-pedido'),valor=e.campo(k,'valor');assert.equal(e.campo(k,'agente').options.length,1);
 await e.type(valor,'-12');soltar();await settle();
 assert.equal(e.campo(k,'agente').options.length,3);assert.equal(e.campo(k,'valor'),valor,'o mesmo campo');assert.equal(d.activeElement,valor);
});

test('15/12: the CPF of the client of the order already comes and the name is typed (Eduardo: "deixa para colocar o nome, e o cpf já vem automático") — it does not hold a value to receive, comes back after each one, another person takes its place, and a key that is the CPF of someone else is warned once',async()=>{
 const e=await setup({me:EQUIPE,pode:{pode_editar:true,pode_conta:false},novoId:NOVO_ID}),d=e.d;
 e.r.doPedido.documento_do_cliente='52998224725';
 const j=await e.pelaLista('2000016301250687'),n=()=>e.calls(ROTA,'POST').length;
 const quem=()=>['nome','documento','chave_pix'].map(k=>e.campo(j,k)?.value);
 assert.deepEqual(quem(),['','529.982.247-25','']);
 assert.equal(e.campo(j,'nome').parentElement.querySelector('small').textContent,'O CPF é o do cliente do pedido. Se quem recebe é outra pessoa, troque.');
 await e.poe(j,'valor','-38,44');await e.poe(j,'observacoes','faltou um item');await e.ir(j);assert.equal(e.erro(j),'Falta preencher: Nome de quem recebe, Chave PIX.');
 await e.poe(j,'nome','Cliente Exemplo');await e.poe(j,'chave_pix','11900000000');await e.ir(j);assert.equal(n(),1);
 const b=e.calls(ROTA,'POST')[0].body;assert.equal(b.valor,'-38,44');
 assert.deepEqual(b.conta,{vencimento:e.w.__pr.hoje(),fornecedor_novo:'Cliente Exemplo',pagamento:{tipo_pessoa:'PF',documento:'529.982.247-25',forma_pagamento:'pix',chave_pix:'11900000000'}});
 assert.deepEqual(quem(),['','529.982.247-25',''],'o próximo também já vem com o CPF');
 // A receber: o CPF que o DaVinci pôs não prende; o que a pessoa digitou, sim (o nome, a chave ou outro CPF).
 await e.poe(j,'valor','50');assert.ok(j.querySelector('[data-pr-recebe]'));assert.equal(e.campo(j,'nome'),null);
 await e.poe(j,'observacoes','x');await e.ir(j);assert.equal(n(),2);assert.deepEqual(Object.keys(e.calls(ROTA,'POST')[1].body.conta),['vencimento']);
 for(const [k,v] of [['nome','Maria'],['chave_pix','a@exemplo.com'],['documento','111.444.777-35']]){
  const antes=e.campo(j,k).value;await e.poe(j,k,v);await e.poe(j,'observacoes','x');await e.poe(j,'valor','50');await e.ir(j);assert.equal(n(),2,k);assert.match(e.erro(j),/^O valor está sem o menos/);
  await e.poe(j,'valor','');await e.poe(j,k,antes);
 }
 // Outra pessoa: troca o CPF e vai; e vai como pessoa jurídica com um CNPJ.
 const manda=async o=>{for(const [k,v] of Object.entries({valor:'-50',observacoes:'x',nome:'Cliente Exemplo',chave_pix:'k',...o}))await e.poe(j,k,v);await e.ir(j);};
 await manda({nome:'Maria Exemplo',documento:'111.444.777-35'});assert.equal(n(),3);assert.deepEqual([e.calls(ROTA,'POST')[2].body.conta.fornecedor_novo,e.calls(ROTA,'POST')[2].body.conta.pagamento.documento],['Maria Exemplo','111.444.777-35']);
 // A chave PIX que é o CPF ou o CNPJ de outra pessoa: avisa uma vez, com a chave toda marcada (digitar troca, não cola).
 let foram=3;
 for(const chave of ['111.444.777-35','11.222.333/0001-81']){
  await manda({chave_pix:chave});assert.equal(n(),foram,chave);assert.equal(e.erro(j),'A chave PIX parece o CPF ou CNPJ de outra pessoa. Se é isso mesmo, clique em Incluir de novo.');
  const el=e.campo(j,'chave_pix');assert.equal(d.activeElement,el);assert.deepEqual([el.selectionStart,el.selectionEnd],[0,el.value.length]);
  await e.ir(j);assert.equal(n(),++foram);
 }
 // O CPF do próprio cliente, o celular, o resto, outro CPF digitado em quem recebe, e o banco: nada a avisar.
 for(const chave of ['529.982.247-25','52998224725','11900000000','22222222222','c@exemplo.com']){await manda({chave_pix:chave});assert.equal(n(),++foram,chave);}
 await manda({documento:'123.456.789-09',chave_pix:'935.411.347-80'});assert.equal(n(),++foram,'a pessoa já trocou o CPF');
 // O duplo clique e o Enter segurado não confirmam o aviso sem dar tempo de ler; confirmada uma chave, outra avisa de novo.
 for(const [k,v] of [['valor','-50'],['observacoes','x'],['nome','Cliente Exemplo'],['chave_pix','935.411.347-80']])await e.poe(j,k,v);
 await e.dupla(j);assert.equal(n(),foram,'duplo clique');assert.match(e.erro(j),/^A chave PIX parece/);
 const enter=async(repeat,ms)=>{await e.passa(ms);e.campo(j,'chave_pix').dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Enter',repeat,bubbles:true,cancelable:true}));await settle();};
 await enter(true,5000);assert.equal(n(),foram,'Enter segurado, por mais tempo que fique');
 await enter(false,1000);assert.equal(n(),++foram);
 // Um CNPJ vem com a pontuação dele, e vai como pessoa jurídica.
 await e.click(j.querySelector('[data-pr-cancelar]'));e.r.doPedido.documento_do_cliente='11222333000181';
 const k=await e.pelaLista('2000016301250687');assert.equal(e.campo(k,'documento').value,'11.222.333/0001-81');
 for(const [c,v] of [['valor','-50'],['observacoes','x'],['nome','Loja Exemplo'],['chave_pix','k']])await e.poe(k,c,v);
 await e.ir(k);assert.equal(e.calls(ROTA,'POST').at(-1).body.conta.pagamento.tipo_pessoa,'PJ');
});

test('15/12: with the registry, a supplier takes the place of the CPF of the client, and going back to typing brings it again',async()=>{
 const e=await setup();e.r.doPedido.documento_do_cliente='52998224725';
 await e.entrar();await e.click('[data-pr-pedido="2000016301250687"]');const j=e.janela('pr-pedido');
 const quem=()=>['nome','documento','chave_pix'].map(k=>e.campo(j,k)?.value);
 assert.deepEqual(quem(),['','529.982.247-25','']);
 await e.poe(j,'agente','f-2');assert.equal(e.campo(j,'nome'),null);assert.equal(e.campo(j,'documento').value,'','o CPF do cliente não vai no cadastro de outro');
 await e.poe(j,'agente','');assert.deepEqual(quem(),['','529.982.247-25','']);
 // O que a pessoa digitou volta; a chave, não (podia ser do outro).
 await e.poe(j,'nome','Joana Outra');await e.poe(j,'documento','111.444.777-35');await e.poe(j,'chave_pix','k');
 await e.poe(j,'agente','f-1');await e.poe(j,'agente','f-2');await e.poe(j,'agente','');assert.deepEqual(quem(),['Joana Outra','111.444.777-35','']);
 // O fornecedor sem dados, completado com o CPF do próprio cliente e a chave de outro CPF: nada a avisar.
 await e.poe(j,'agente','f-2');for(const [k,v] of [['valor','-80'],['observacoes','x'],['documento','529.982.247-25'],['chave_pix','111.444.777-35']])await e.poe(j,k,v);
 await e.ir(j);assert.equal(e.calls(ROTA,'POST').at(-1).body.conta.agente_id,'f-2');
 assert.deepEqual(quem(),['','529.982.247-25',''],'depois de incluir, o CPF do cliente');
 await e.poe(j,'agente','f-1');await e.poe(j,'valor','-80');await e.poe(j,'observacoes','x');await e.ir(j);
 assert.deepEqual(e.calls(ROTA,'POST').at(-1).body.conta,{vencimento:e.w.__pr.hoje(),agente_id:'f-1'});
 // O CPF que já é de outro fornecedor também leva o cursor ao campo.
 await e.poe(j,'agente','f-2');await e.poe(j,'valor','-80');await e.poe(j,'observacoes','x');await e.poe(j,'documento','529.982.247-25');await e.poe(j,'chave_pix','k');
 e.r.incluir=[409,{detail:{code:'documento_repetido',mensagem:'Este CPF / CNPJ já está no fornecedor “X”.'}}];await e.ir(j);
 assert.equal(e.d.activeElement,e.campo(j,'documento'));
});

test('15/12: what the person typed is never replaced by the CPF of the client — the window read again, the step and back, another line reversed, a send without an answer; a name or a key alone does not bring the CPF next to it; an order without it stays blank and says nothing',async()=>{
 const e=await setup({itens:[item('r1',{centro:'Mala',pedido:'2000016301250687',valor:-10}),item('r9',{centro:'Mala',pedido:'2000016301250687',valor:-20})]});e.r.doPedido.documento_do_cliente='52998224725';
 await e.entrar();await e.click('[data-pr-pedido="2000016301250687"]');const j=e.janela('pr-pedido');
 const quem=()=>['nome','documento','chave_pix'].map(k=>e.campo(j,k)?.value),joana=['Joana Outra','111.444.777-35','j@exemplo.com'];
 const rele=async()=>{await e.w.__pr.janela().depois();await settle();};
 const poe=async v=>{for(const [i,k] of ['nome','documento','chave_pix'].entries())await e.poe(j,k,v[i]);};
 await poe(joana);await rele();assert.deepEqual(quem(),joana,'a janela lida de novo');
 await e.click(j.querySelector('[data-pr-gerar-um="r1"]'));await e.click(j.querySelector('[data-pr-voltar]'));assert.deepEqual(quem(),joana,'a etapa e a volta');
 await e.click(j.querySelector('[data-pr-estornar-um="r9"]'));await e.ir(j);assert.match(j.querySelector('[data-pr-feito]').textContent,/estornado/);assert.deepEqual(quem(),joana,'outra linha estornada');
 // O envio sem resposta: a lista é relida e o digitado fica.
 await e.poe(j,'valor','-5');await e.poe(j,'observacoes','x');const real=e.w.fetch;e.w.fetch=async(u,o)=>{if(o?.method==='POST')throw new Error('rede');return real(u,o);};
 await e.ir(j);e.w.fetch=real;assert.match(e.erro(j),/^Pode ter sido gravado/);assert.deepEqual(quem(),joana,'sem resposta');
 for(const so of [['','','j@exemplo.com'],['Joana Outra','',''],['','111.444.777-35','']]){await poe(so);await rele();assert.deepEqual(quem(),so,'o CPF do cliente não entra ao lado do digitado');}
 // M-1104 (18/12/2026): o parceiro escolhido que não vem na lista relida (ficou inativo) segue como opção, selecionado,
 // e o que estava na janela fica (antes, ele saía e voltava o CPF do cliente); a recusa, se houver, é a do servidor.
 for(const chave of ['','k']){
  await e.poe(j,'agente','');await poe(['','','']);await e.poe(j,'agente','f-2');if(chave)await e.poe(j,'chave_pix',chave);
  const antes=quem();
  const todos=e.r.fornecedores;e.r.fornecedores=todos.filter(f=>f.id!=='f-2');e.w.__pr.janela().lendoFornecedores=null;await rele();
  assert.equal(e.campo(j,'agente').value,'f-2',`chave "${chave}"`);assert.deepEqual(quem(),antes,`chave "${chave}"`);
  assert.deepEqual([...e.campo(j,'agente').querySelectorAll('option')].filter(o=>o.value==='f-2').map(o=>[o.textContent,o.selected]),[['Zé do Frete',true]]);
  e.r.fornecedores=todos;e.w.__pr.janela().lendoFornecedores=null;await rele();
 }
 await e.click(j.querySelector('[data-pr-cancelar]'));e.r.doPedido.documento_do_cliente=null;await e.click('[data-pr-pedido="2000016301250687"]');
 const k=e.janela('pr-pedido');assert.equal(e.campo(k,'documento').value,'');assert.equal(e.campo(k,'nome').parentElement.querySelector('small'),null);
});

// ─── A revisão de 15/12/2026 ─────────────────────────────────────────────────────────────────────
const COM_ESTOQUE={...EQUIPE,id:'u-eq2',permissions:{...EQUIPE.permissions,controle_estoque:{view:true,edit:true}},colunas:{pedidos:{ocultas:[],sem_layout:false,padrao:['pedido','data','cliente','situacao','plataforma','conta']}}};
test('15/12 review: the door of the teams — with the Controle de Estoque the Reembolso column starts hidden, so the bar of the list has "+ Reembolso": it asks the number, opens the form and reads the sum again only with the column in sight; not for the whole Pedidos (it has the subtab) nor for who only reads',async()=>{
 const e=await setup({me:COM_ESTOQUE,pode:{pode_editar:true,pode_conta:false},novoId:NOVO_ID}),d=e.d;
 if(d.querySelector('[data-pv-subaba="pedidos"]'))await e.click('[data-pv-subaba="pedidos"]');
 assert.ok(!e.subabas().some(s=>/Reembolsos/.test(s)));assert.equal(d.querySelector('td.pv-reembolso-celula'),null,'a coluna começa escondida');
 const b=d.querySelector('#pv-bar [data-pv-reembolso-incluir]');assert.equal(b.textContent,'+ Reembolso');
 await e.click(b);const i=e.janela('pr-incluir');assert.ok(i);
 await e.type(e.campo(i,'pedido'),'2000016301250687');await e.ir(i);
 const j=e.janela('pr-pedido');assert.ok(e.campo(j,'chave_pix'));
 await e.poe(j,'valor','-12');await e.poe(j,'observacoes','x');await e.poe(j,'nome','Cliente Exemplo');await e.poe(j,'documento','529.982.247-25');await e.poe(j,'chave_pix','c@exemplo.com');await e.ir(j);
 assert.match(j.querySelector('[data-pr-feito]').textContent,/^Reembolso incluído: R\$ 12,00/);assert.equal(e.calls(ROTA,'POST').length,1);
 assert.deepEqual(plain(e.w.__pr.barrados()),[]);assert.ok(d.getElementById('pv-bar'),'continua na lista de Pedidos');
 const vazio=async me=>{const x=await setup(me);if(x.d.querySelector('[data-pv-subaba="pedidos"]'))await x.click('[data-pv-subaba="pedidos"]');assert.ok(x.d.getElementById('pv-bar'));return x.d.querySelector('[data-pv-reembolso-incluir]');};
 assert.equal(await vazio({}),null,'o Pedidos inteiro inclui pela subaba');
 assert.equal(await vazio({me:{...COM_ESTOQUE,permissions:{...COM_ESTOQUE.permissions,reembolso:{view:true}}}}),null,'só ver');
 assert.equal(await vazio({me:SO_PEDIDOS}),null,'sem o Reembolso');
});

test('15/12 review: the answer lost on the way — the window says it may have been recorded and the same send goes with the same key (DaVinci gives back the first); answered, the key is dropped, so an equal reimbursement on purpose is another one; the one without an account to receive has a key too',async()=>{
 const e=await setup();await e.entrar();await e.click('[data-pr-pedido="2000016301250687"]');
 const j=e.janela('pr-pedido'),chaves=[],real=e.w.fetch;let cai=null;
 e.w.fetch=async(u,o)=>{const post=String(u).endsWith(ROTA)&&o?.method==='POST';if(post)chaves.push(o.headers['Idempotency-Key']);if(post&&cai==='rede')throw new Error('rede');if(post&&cai)return {ok:false,status:cai,json:async()=>({})};return real(u,o);};
 const preenche=async()=>{await e.poe(j,'valor','-50');await e.poe(j,'observacoes','x');await e.poe(j,'agente','f-1');};
 await preenche();
 cai='rede';await e.ir(j);assert.equal(e.erro(j),'Pode ter sido gravado: repita o MESMO envio para conferir (nada é lançado duas vezes).');
 cai=502;await e.ir(j);assert.match(e.erro(j),/^Pode ter sido gravado/);assert.equal(e.campo(j,'valor').value,'-50');
 cai=null;await e.ir(j);assert.equal(chaves.length,3);assert.ok(chaves[0]);assert.equal(new Set(chaves).size,1,'a mesma chave nas três');
 await preenche();await e.ir(j);assert.equal(chaves.length,4);assert.notEqual(chaves[3],chaves[0],'de propósito, é outro');
 // A recusa solta a chave: corrigido, é outro envio.
 await preenche();e.r.incluir=[422,{detail:{code:'x',mensagem:'Não.'}}];await e.ir(j);assert.equal(e.erro(j),'Não.');e.r.incluir=null;await e.ir(j);assert.notEqual(chaves[5],chaves[4]);
 await e.click(j.querySelector('[data-pr-cancelar]'));
 e.r.doPedido.recebe_de=null;await e.click('[data-pr-pedido="261130KQCTTCRB"]');
 const k=e.janela('pr-pedido');await e.poe(k,'valor','5');await e.poe(k,'observacoes','x');await e.ir(k);
 assert.equal(chaves.length,7);assert.ok(chaves[6]);
});

test('15/12 second review: without an answer, the window and the list behind read again and show what was recorded; the fields are locked while it sends; the notice stays when a field changes; another body first shows the list of now and only goes on the second click; the Estoque screen clearing the session storage does not change the key',async()=>{
 const e=await setup();await e.entrar();await e.click('[data-pr-pedido="2000016301250687"]');
 const j=e.janela('pr-pedido'),chaves=[],real=e.w.fetch;let cai=false,travado=null;
 const linhas=()=>j.querySelectorAll('.pr-tabela tbody tr').length,lista=()=>e.calls(ROTA,'GET').length;
 e.w.fetch=async(u,o)=>{
  if(!(String(u).endsWith(ROTA)&&o?.method==='POST'))return real(u,o);
  chaves.push(o.headers['Idempotency-Key']);travado=j.querySelector('[data-pr-bloco="incluir"]').disabled;
  if(!cai)return real(u,o);
  await real(u,o);throw new Error('rede');
 };
 const antes=linhas(),lidas=lista();
 await e.poe(j,'agente','f-1');await e.poe(j,'valor','-50');await e.poe(j,'observacoes','x');
 cai=true;await e.ir(j);
 assert.equal(travado,true,'enviando, os campos ficam travados');assert.equal(j.querySelector('[data-pr-bloco="incluir"]').disabled,false);
 assert.match(e.erro(j),/^Pode ter sido gravado/);assert.equal(linhas(),antes+1,'a linha gravada aparece na janela');assert.equal(lista(),lidas+1,'e a lista de trás é relida');
 assert.equal(e.campo(j,'valor').value,'-50','o que foi digitado fica');
 // O quadro do Estoque limpa o sessionStorage: o mesmo envio continua com a mesma chave.
 e.w.sessionStorage.clear();await e.ir(j);assert.equal(chaves.length,2);assert.equal(chaves[1],chaves[0]);
 // Mudou algo: o aviso fica, e o 1º clique só mostra a lista de agora.
 await e.poe(j,'agente','');assert.match(e.erro(j),/^Pode ter sido gravado/);
 await e.poe(j,'nome','Cliente Exemplo');await e.poe(j,'documento','529.982.247-25');await e.poe(j,'chave_pix','c@exemplo.com');
 cai=false;await e.ir(j);assert.equal(chaves.length,2,'nada foi mandado');
 assert.equal(e.erro(j),'O envio anterior pode ter sido gravado: confira a lista acima. Se ele não está lá, clique em Incluir de novo.');
 await e.ir(j);assert.equal(chaves.length,3);assert.notEqual(chaves[2],chaves[0]);assert.equal(e.erro(j),'');
});

test('15/12 second review: the supplier completed in the step "Gerar conta" is no longer asked for the payment data in the form; the registry that fails to read again keeps the list of before; Estornar with the reading failing says it was done',async()=>{
 const e=await setup({itens:[item('r1',{centro:'Mala',pedido:'2000016301250687',valor:-10}),item('r9',{centro:'Mala',pedido:'2000016301250687',valor:-20})]});await e.entrar();
 await e.click('[data-pr-pedido="2000016301250687"]');const j=e.janela('pr-pedido');
 await e.poe(j,'agente','f-2');assert.ok(e.campo(j,'chave_pix'));
 await e.click(j.querySelector('[data-pr-gerar-um="r1"]'));await e.poe(j,'agente','f-2');await e.poe(j,'f.documento','529.982.247-25');await e.poe(j,'f.chave_pix','ze@exemplo.com');
 e.r.fornecedores.find(f=>f.id==='f-2').com_dados_de_pagamento=true;await e.ir(j);
 assert.equal(e.campo(j,'agente').value,'f-2');assert.ok(j.querySelector('[data-pr-do-cadastro]'));assert.equal(e.campo(j,'chave_pix'),null);
 const real=e.w.fetch;let cai='/fornecedores';e.w.fetch=async(u,o)=>{if(cai&&String(u).includes(cai))throw new Error('rede');return real(u,o);};
 await e.poe(j,'valor','-7');await e.poe(j,'observacoes','x');await e.ir(j);
 await e.poe(j,'agente','f-1');assert.ok(j.querySelector('[data-pr-do-cadastro]'),'a lista de antes continua valendo');
 cai='/reembolsos/pedido';await e.click(j.querySelector('[data-pr-estornar-um="r9"]'));await e.ir(j);
 assert.equal(j.querySelector('[data-pr-feito]').textContent,'Reembolso estornado.');
 assert.equal(j.querySelector('[data-pr-corpo] [role="alert"]').textContent,'Não consegui reler a lista agora: feche e abra de novo.');
});

test('15/12 second review: the Atualizar of the teams reads the Reembolso column again',async()=>{
 const e=await setup({me:EQUIPE,pode:{pode_editar:true,pode_conta:false},novoId:NOVO_ID});
 const aba=e.d.querySelector('[data-pv-subaba="pedidos"]');if(aba&&!aba.classList.contains('active'))await e.click(aba);
 const n=()=>e.calls('/api/pedidos-venda/reembolso').length,antes=n();assert.ok(antes>0);
 await e.click([...e.d.querySelectorAll('#pv-bar button')].find(b=>/Atualizar/.test(b.textContent)));
 assert.equal(n(),antes+1);
});

test('15/12 review: changing who receives clears the key of the other one, in the form and in the step; the Fornecedor field stays in place (typing the name in it keeps finding the right one); the registry is read again after each account; recorded and only the reading failed, the window says it was recorded',async()=>{
 const e=await setup({itens:[item('r1',{centro:'Mala',pedido:'2000016301250687',valor:-10}),item('r9',{centro:'Mala',pedido:'2000016301250687',valor:-20})]});await e.entrar();
 e.r.fornecedores.push({id:'f-3',nome:'Ana Frete',tipo_pessoa:'PF',documento:'11144477735',com_dados_de_pagamento:false});
 await e.click('[data-pr-pedido="2000016301250687"]');
 const j=e.janela('pr-pedido'),sel=e.campo(j,'agente');
 await e.poe(j,'valor','-7');await e.poe(j,'observacoes','x');await e.poe(j,'nome','Cliente Exemplo');await e.poe(j,'chave_pix','c@exemplo.com');
 await e.poe(j,'agente','f-2');assert.equal(e.campo(j,'chave_pix').value,'');
 await e.poe(j,'documento','529.982.247-25');await e.poe(j,'chave_pix','ze@exemplo.com');
 await e.poe(j,'agente','f-3');assert.equal(e.campo(j,'agente'),sel,'o mesmo campo');assert.deepEqual(['valor','documento','chave_pix'].map(k=>e.campo(j,k).value),['-7','11144477735','']);
 await e.ir(j);assert.equal(e.erro(j),'Falta preencher: Chave PIX.');
 await e.poe(j,'agente','');assert.deepEqual(['nome','documento','chave_pix'].map(k=>e.campo(j,k).value),['Cliente Exemplo','',''],'o nome digitado antes volta; o CPF e a chave dos outros, não');
 // A etapa "Gerar conta" de um reembolso de antes: o mesmo cuidado; a lista é lida de novo depois de cada conta.
 const lidas=()=>e.calls(`${ROTA}/fornecedores`,'GET').length;assert.equal(lidas(),1);
 await e.click(j.querySelector('[data-pr-gerar-um="r1"]'));
 const s=e.campo(j,'agente');await e.poe(j,'agente','f-2');await e.poe(j,'f.chave_pix','ze@exemplo.com');
 await e.poe(j,'agente','f-3');assert.equal(e.campo(j,'agente'),s);assert.equal(e.campo(j,'f.chave_pix').value,'');assert.equal(e.campo(j,'f.documento').value,'11144477735');
 await e.poe(j,'f.chave_pix','ana@exemplo.com');await e.ir(j);assert.equal(lidas(),2);
 // Gravou e a releitura caiu.
 const real=e.w.fetch;e.w.fetch=async(u,o)=>{if(String(u).includes('/reembolsos/pedido'))throw new Error('rede');return real(u,o);};
 await e.poe(j,'valor','-7');await e.poe(j,'observacoes','x');await e.poe(j,'agente','f-1');await e.ir(j);
 assert.match(j.querySelector('[data-pr-feito]').textContent,/^Reembolso incluído: R\$ 7,00/);
 assert.equal(j.querySelector('[data-pr-corpo] [role="alert"]').textContent,'Não consegui reler a lista agora: feche e abra de novo.');
 assert.equal(j.querySelector('[data-pr-ir]').disabled,true);
});

test('M-748 item 5: the trash sends the marked rows to DaVinci, takes out what it excluded and says why the others stayed',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 for(const id of ['r1','r3','r4','r6'])await e.pick(id);
 assert.equal(d.querySelector('[data-pr-lixeira]').disabled,false);await e.click('[data-pr-lixeira]');
 const j=e.janela('pr-lixeira');
 assert.match(j.querySelector('.pr-pergunta').textContent,/^Excluir 4 reembolsos marcados\?/);
 assert.deepEqual([...j.querySelectorAll('.form-footer button')].map(b=>b.textContent),['Cancelar','Excluir']);
 await e.ir(j);
 assert.deepEqual(e.calls(`${ROTA}/excluir-varios`,'POST').at(-1).body,{ids:['r1','r3','r4','r6']});
 assert.equal(e.janela('pr-lixeira'),null);assert.deepEqual(e.ids(),['r2','r3','r4','r5']);
 assert.equal(e.notice(),'2 reembolsos excluídos · 2 ficaram: Tem conta aberta: estorne a conta antes. Já foi paga ou recebida: não pode ser excluída.');
 assert.equal(e.contagem(),'4 reembolsos · 2 selecionados×','os que ficaram seguem marcados');
 // Cancelar não chama nada.
 await e.click('[data-pr-lixeira]');await e.click(e.janela('pr-lixeira').querySelector('[data-pr-cancelar]'));
 assert.equal(e.janela('pr-lixeira'),null);assert.equal(e.calls(`${ROTA}/excluir-varios`).length,1);
});

// 11/12/2026 (Marco): "o gerar conta … só deve ocorrer no mesmo lugar daonde ele já gera o reembolso ali no pedido
// … todo processo por ali". Não há mais janela à parte: o "Gerar conta" e o "A pagar"/"A receber" da subaba abrem a
// janela "Reembolsos do pedido" já na etapa, e é nela que a conta é gerada e estornada.
test('M-750 itens 2 e 3, in the window of the order: "Gerar conta" on a negative value opens "Reembolsos do pedido" on the step "Gerar conta a pagar" — the supplier list in two groups plus the new one, Vencimento today, the rest read-only, the amber notice; a supplier without payment data is completed there; done, the window goes back to the list of the order',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 await e.click('[data-pr-gerar="r1"]');
 assert.equal(e.janela('pr-gerar'),null,'sem janela à parte');
 const j=e.janela('pr-pedido');
 assert.deepEqual(e.calls(`${ROTA}/pedido`,'GET').at(-1).params,{numero:'2000016301250687'});
 assert.equal(j.querySelector('h2').textContent,'Reembolsos do pedido 2000016301250687');assert.ok(j.querySelector('h2 .store-mark'));assert.equal(j.getAttribute('aria-label'),'Reembolsos do pedido Mercado Livre 2000016301250687');
 assert.equal(j.querySelector('[data-pr-sub]').textContent,'Gerar conta a pagar');assert.equal(j.querySelector('.pr-tabela'),null,'a etapa no lugar da lista');
 assert.equal(e.calls(`${ROTA}/fornecedores`,'GET').length,1);
 const lista=e.campo(j,'agente');
 assert.deepEqual([...lista.children].map(o=>o.tagName==='OPTGROUP'?[o.label,[...o.children].map(x=>x.textContent)]:o.textContent),
  ['Escolha…','Incluir parceiro novo',['Com dados de pagamento',['Oficina Silva']],['Sem dados de pagamento: completar',['Zé do Frete']]]);
 assert.equal(e.campo(j,'vencimento').value,e.w.__pr.hoje(),'hoje');
 assert.deepEqual([...j.querySelectorAll('.pr-campo.is-lido')].map(c=>[c.querySelector('span').textContent,c.querySelector('output').textContent]),
  [['Valor','R$ 1.234,56'],['Centro de custo','Mala'],['Observação','Reembolso Manutenção · pedido 2000016301250687']]);
 assert.equal(j.querySelector('.pr-aviso').textContent,'Só chega em Contas › Pagar parceiro com dados de pagamento');
 assert.equal(e.css(j.querySelector('.pr-aviso')).backgroundColor,'rgb(255, 251, 235)');
 assert.deepEqual([...j.querySelectorAll('.form-footer button')].map(b=>b.textContent),['Voltar','Gerar conta']);
 // Sem escolher: a janela pede. Com dados: sem bloco nenhum e gera.
 await e.ir(j);assert.equal(e.erro(j),'Escolha o Parceiro.');
 lista.value='f-1';await e.change(e.campo(j,'agente'));assert.equal(j.querySelector('[data-pr-bloco="pagamento"]'),null);
 // Sem dados de pagamento: o bloco "Dados de pagamento de X" (PIX pede a chave; transferência, banco, agência e conta).
 e.campo(j,'agente').value='f-2';await e.change(e.campo(j,'agente'));
 const bloco=()=>j.querySelector('[data-pr-bloco="pagamento"]');
 assert.equal(bloco().querySelector('legend').textContent,'Dados de pagamento de Zé do Frete');
 assert.deepEqual([...bloco().querySelectorAll('.pr-campo>span')].map(s=>s.textContent),['Tipo','CPF / CNPJ *','Forma *','Chave PIX *']);
 assert.equal(e.campo(j,'f.tipo_pessoa').value,'PF','o tipo do cadastro');
 await e.ir(j);assert.match(e.erro(j),/^Só chega em Contas › Pagar parceiro com dados de pagamento: complete/);assert.equal(e.calls(`${ROTA}/r1/conta`).length,0);
 e.campo(j,'f.forma_pagamento').value='transferencia';await e.change(e.campo(j,'f.forma_pagamento'));
 assert.deepEqual([...bloco().querySelectorAll('.pr-campo>span')].map(s=>s.textContent),['Tipo','CPF / CNPJ *','Forma *','Banco *','Agência *','Conta *']);
 await e.type(e.campo(j,'f.documento'),'529.982.247-25');await e.type(e.campo(j,'f.banco'),'Banco X');await e.type(e.campo(j,'f.agencia'),'0001');await e.type(e.campo(j,'f.conta'),'12345-6');
 await e.ir(j);
 assert.deepEqual(e.calls(`${ROTA}/r1/conta`,'POST').at(-1).body,{vencimento:e.w.__pr.hoje(),agente_id:'f-2',pagamento:{tipo_pessoa:'PF',documento:'529.982.247-25',forma_pagamento:'transferencia',banco:'Banco X',agencia:'0001',conta:'12345-6'}});
 // Gerada: a janela fica, de volta na lista do pedido, com o que foi feito escrito nela; a subaba atrás lê de novo.
 assert.equal(e.janela('pr-pedido'),j,'a janela fica');
 assert.match(j.querySelector('[data-pr-feito]').textContent,/^R\$ 1234,56 em Contas › Pagar para Zé do Frete, vencimento /);
 assert.deepEqual([...j.querySelectorAll('.pr-tabela tbody tr')].map(tr=>tr.children[2].textContent),['A pagar']);
 assert.ok(j.querySelector('[data-pr-conta-um="r1"]'),'na janela, o clique agora estorna a conta');
 assert.deepEqual([...j.querySelectorAll('.form-footer button')].map(b=>[b.textContent,b.disabled]),[['Cancelar',false],['Incluir',false]]);
 assert.equal(e.calls(ROTA,'GET').length,2,'a subaba leu de novo');
 assert.equal(e.texto('r1','Contas'),'A pagar');assert.match(e.notice(),/^R\$ 1234,56 em Contas › Pagar para Zé do Frete, vencimento /);
 assert.ok(e.cell('r1','Contas').querySelector('[data-pr-estornar="r1"]'),'na subaba, o clique leva ao estorno da conta');
});

test('M-750 item 3, in the window of the order: "Incluir fornecedor novo" asks the name and the payment data in the same step; the refusal of DaVinci stays in it; Voltar and Esc go back to the list of the order without generating',async()=>{
 const e=await setup(),d=e.d;await e.entrar();await e.click('[data-pr-gerar="r1"]');
 const j=e.janela('pr-pedido');
 e.campo(j,'agente').value='novo';await e.change(e.campo(j,'agente'));
 assert.equal(j.querySelector('[data-pr-bloco="pagamento"] legend').textContent,'Incluir parceiro');
 assert.deepEqual([...j.querySelectorAll('[data-pr-bloco="pagamento"] .pr-campo>span')].map(s=>s.textContent),['Nome *','Tipo','CPF / CNPJ *','Forma *','Chave PIX *']);
 await e.ir(j);assert.equal(e.erro(j),'Digite o Nome do parceiro.');
 await e.type(e.campo(j,'f.nome'),' Maria Costura ');await e.type(e.campo(j,'f.documento'),'11.222.333/0001-81');await e.type(e.campo(j,'f.chave_pix'),'chave-de-teste');
 e.campo(j,'vencimento').value='2026-12-20';await e.change(e.campo(j,'vencimento'));
 e.r.conta=[422,{detail:{code:'cnpj_invalido',mensagem:'CNPJ inválido.'}}];await e.ir(j);
 assert.equal(e.erro(j),'CNPJ inválido.');assert.equal(d.activeElement,e.campo(j,'f.documento'),'o cursor vai para o CNPJ');assert.equal(e.campo(j,'f.nome').value,' Maria Costura ','o digitado fica');assert.equal(j.querySelector('[data-pr-sub]').textContent,'Gerar conta a pagar','segue na etapa');
 // Voltar e o Esc: a lista do pedido, sem gerar; a linha segue "Gerar conta" e abre a etapa de novo (em branco).
 await e.click(j.querySelector('[data-pr-voltar]'));
 assert.ok(j.querySelector('.pr-tabela'));assert.equal(e.erro(j),'');assert.equal(j.querySelector('[data-pr-gerar-um="r1"]').textContent,'Gerar conta');
 await e.click(j.querySelector('[data-pr-gerar-um="r1"]'));assert.equal(e.campo(j,'agente').value,'');
 const esc=new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true});j.dispatchEvent(esc);await settle();
 assert.equal(e.janela('pr-pedido'),j,'o Esc volta, não fecha');assert.ok(j.querySelector('.pr-tabela'));
 await e.click(j.querySelector('[data-pr-gerar-um="r1"]'));
 e.campo(j,'agente').value='novo';await e.change(e.campo(j,'agente'));
 await e.type(e.campo(j,'f.nome'),' Maria Costura ');await e.type(e.campo(j,'f.documento'),'11.222.333/0001-81');await e.type(e.campo(j,'f.chave_pix'),'chave-de-teste');
 e.campo(j,'vencimento').value='2026-12-20';await e.change(e.campo(j,'vencimento'));
 e.r.conta=null;await e.ir(j);
 assert.deepEqual(e.calls(`${ROTA}/r1/conta`,'POST').at(-1).body,{vencimento:'2026-12-20',fornecedor_novo:'Maria Costura',pagamento:{tipo_pessoa:'PJ',documento:'11.222.333/0001-81',forma_pagamento:'pix',chave_pix:'chave-de-teste'}});
 assert.equal(e.texto('r1','Contas'),'A pagar');
});

test('M-750 itens 4 e 5, in the window of the order: a positive value opens the step "Gerar conta a receber" with the platform as the client (no platform: it says so and does not generate); "A pagar"/"A receber" open the question that takes the account out; an order DaVinci does not find still generates from the subtab',async()=>{
 const e=await setup(),d=e.d;await e.entrar();
 await e.click('[data-pr-gerar="r2"]');
 let j=e.janela('pr-pedido');
 assert.equal(j.querySelector('[data-pr-sub]').textContent,'Gerar conta a receber');
 assert.deepEqual([...j.querySelectorAll('.pr-campo.is-lido')].map(c=>[c.querySelector('span').textContent,c.querySelector('output').textContent]),
  [['Cliente','Shopee'],['Valor','R$ 30,00'],['Centro de custo','Celular'],['Observação','Reembolso Entregue · pedido 261130KQCTTCRB']]);
 assert.equal(e.campo(j,'agente'),null);
 await e.ir(j);
 assert.deepEqual(e.calls(`${ROTA}/r2/conta`,'POST').at(-1).body,{vencimento:e.w.__pr.hoje()});
 assert.equal(e.texto('r2','Contas'),'A receber');assert.equal(j.querySelector('[data-pr-conta-um="r2"]').textContent,'A receber');
 await e.click(j.querySelector('[data-pr-cancelar]'));assert.equal(e.janela('pr-pedido'),null);
 // Sem plataforma: o erro fica na etapa e o botão não gera.
 const s=await setup({itens:[item('x1',{centro:'Mala',pedido:'PO-1',conta:'Temu',plataforma:null,valor:12})]});await s.entrar();
 await s.click('[data-pr-gerar="x1"]');j=s.janela('pr-pedido');
 assert.match(j.querySelector('.pr-aviso.is-erro').textContent,/não tem plataforma/);assert.equal(j.querySelector('[data-pr-ir]').disabled,true);
 await s.click(j.querySelector('[data-pr-fechar]'));assert.equal(s.janela('pr-pedido'),null);
 // Estornar a conta aberta: a pergunta com o nome; Voltar não chama nada e mostra a lista do pedido; Estornar volta
 // a linha para "Gerar conta", na janela e na subaba.
 await e.click('[data-pr-estornar="r3"]');j=e.janela('pr-pedido');
 assert.equal(e.janela('pr-estornar'),null,'sem janela à parte');
 assert.equal(j.querySelector('.pr-pergunta').textContent,'A conta de Oficina Silva sai de Contas › Pagar e o reembolso volta para Gerar conta.');
 assert.deepEqual([...j.querySelectorAll('.form-footer button')].map(b=>b.textContent),['Voltar','Estornar']);
 await e.click(j.querySelector('[data-pr-voltar]'));assert.equal(e.calls(`${ROTA}/r3/conta`).length,0);
 assert.deepEqual([...j.querySelectorAll('.pr-tabela tbody tr')].map(tr=>tr.children[2].textContent),['A pagar']);
 await e.click(j.querySelector('[data-pr-conta-um="r3"]'));await e.ir(j);
 assert.deepEqual(e.calls(`${ROTA}/r3/conta`).map(c=>c.method),['DELETE']);
 assert.equal(e.janela('pr-pedido'),j);assert.equal(j.querySelector('[data-pr-feito]').textContent,'Conta estornada: o reembolso voltou para “Gerar conta”.');
 assert.ok(j.querySelector('[data-pr-gerar-um="r3"]'));
 assert.equal(e.texto('r3','Contas'),'Gerar conta');assert.ok(e.cell('r3','Contas').querySelector('[data-pr-gerar="r3"]'));
 await e.click(j.querySelector('[data-pr-cancelar]'));
 // A que entrou em Receber diz "Contas › Receber" na pergunta.
 await e.click('[data-pr-estornar="r2"]');assert.equal(e.janela('pr-pedido').querySelector('.pr-pergunta').textContent,'A conta de Shopee sai de Contas › Receber e o reembolso volta para Gerar conta.');
 await e.click(e.janela('pr-pedido').querySelector('[data-pr-fechar]'));
 // O pedido que o DaVinci não acha (um automático antigo): a etapa abre com a linha da subaba, gera, e a janela
 // fecha com o aviso na tela (não há lista do pedido para onde voltar).
 e.r.doPedido['2000016301250687']=404;
 await e.click('[data-pr-gerar="r1"]');j=e.janela('pr-pedido');
 assert.equal(j.querySelector('[data-pr-sub]').textContent,'Gerar conta a pagar');
 e.campo(j,'agente').value='f-1';await e.change(e.campo(j,'agente'));await e.ir(j);
 assert.equal(e.calls(`${ROTA}/r1/conta`,'POST').length,1);assert.equal(e.janela('pr-pedido'),null);
 assert.match(e.notice(),/^R\$ 1234,56 em Contas › Pagar para Oficina Silva/);assert.equal(e.texto('r1','Contas'),'A pagar');
});

// 11/12/2026 (Marco, depois da virada: "ativa pedidos pra eles ver o reembolso", "quem usa hoje"): as equipes de
// venda (israel, londres, marrocos) lançavam pela tela antiga; passam a ter a subaba no Pedidos de consulta.
// 15/12/2026 (Eduardo: "essa página de reembolso é só para aparecer para admin, o pessoal na verdade faz pelo pedidos
// mesmo"): a subaba é só de quem abre o Pedidos inteiro; a equipe tem a coluna Reembolso e a janela do pedido.
test('11/12 + 15/12: the sales teams (Pedidos de consulta + Reembolso) do it all from the list of Pedidos — the Reembolso column opens the window of the order; no Reembolsos subtab, no account, no registry, no trash',async()=>{
 const e=await setup({me:EQUIPE,pode:{pode_editar:true,pode_conta:false},novoId:NOVO_ID}),d=e.d;
 // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador: abre na Manutenção, a 1ª subaba que ela tem.
 assert.deepEqual(e.subabas(),['Manutenção*','Pedidos'],'sem a subaba Reembolsos');
 const j=await e.pelaLista('2000016301250687');
 assert.deepEqual(e.calls(`${ROTA}/pedido`,'GET').at(-1).params,{numero:'2000016301250687'});assert.equal(e.calls(ROTA,'GET').length,0,'a lista da subaba nem é lida');
 assert.equal(j.querySelector('[data-pr-sub]').textContent,'1 reembolso · o novo que não foi pago pode ser estornado');
 const contas=j.querySelector('.pr-tabela tbody tr').children[2];
 assert.equal(contas.querySelector('button'),null,'Contas sem clique');assert.equal(contas.textContent,'Gerar conta');
 assert.match(contas.outerHTML,/A conta ainda não foi gerada \(quem gera é o administrador\)/);
 assert.ok(j.querySelector('[data-pr-estornar-um="r1"]'));assert.ok(j.querySelector('[data-pr-bloco="incluir"]'));
 assert.equal(j.querySelector('[data-pr-campo="situacao"]'),null,'14/12: sem o campo Situação');
 assert.equal(e.calls(`${ROTA}/fornecedores`).length,0,'a equipe não lê o cadastro');
 await e.click(j.querySelector('[data-pr-cancelar]'));assert.equal(e.janela('pr-pedido'),null);
 // Estornar o novo ainda sem conta: pergunta e apaga.
 e.r.itens.unshift(item(NOVO_ID(1),{centro:'Celular',pedido:'261130KQCTTCRB',valor:-5}));
 const k=await e.pelaLista('261130KQCTTCRB');
 await e.click(k.querySelector(`[data-pr-estornar-um="${NOVO_ID(1)}"]`));await e.ir(k);
 assert.deepEqual(e.calls(`${ROTA}/${NOVO_ID(1)}`).map(c=>c.method),['DELETE']);
 await e.click(k.querySelector('[data-pr-cancelar]'));
 // O pedido de outra equipe: a frase do DaVinci na janela.
 e.r.doPedido['2000019863142634']=403;
 assert.match((await e.pelaLista('2000019863142634')).textContent,/Este pedido é de uma loja de outra equipe\./);
 // O portão da tela: nada do que a equipe usa foi barrado; a conta, os fornecedores e a lixeira nem saem daqui.
 assert.deepEqual(plain(e.w.__pr.barrados()),[]);
 for(const [rota,method] of [[`${ROTA}/${NOVO_ID(1)}/conta`,'POST'],[`${ROTA}/fornecedores`,'GET'],[`${ROTA}/excluir-varios`,'POST']])await assert.rejects(e.w.fetch(rota,{method}),/Fora do acesso desta tela/);
 assert.equal(e.calls(`${ROTA}/${NOVO_ID(1)}/conta`).length+e.calls(`${ROTA}/fornecedores`).length+e.calls(`${ROTA}/excluir-varios`).length,0);
});

test('11/12 + 15/12: the team with Reembolso only "ver" reads the window of the order and includes nothing; the whole Pedidos also opens it by the number of the subtab',async()=>{
 const ver={...EQUIPE,permissions:{erp_pedidos:{view:true},pedidos_manutencao:{view:true},reembolso:{view:true}}};
 const e=await setup({me:ver,pode:{pode_editar:false,pode_conta:false}});
 const j=await e.pelaLista('2000016301250687');
 assert.equal(j.querySelector('[data-pr-sub]').textContent,'1 reembolso');
 assert.equal(j.querySelector('[data-pr-bloco="incluir"]'),null);assert.equal(j.querySelector('[data-pr-estornar-um]'),null);
 assert.deepEqual([...j.querySelectorAll('.form-footer button')].map(b=>b.textContent),['Fechar']);
 // O Pedidos inteiro: o número também abre a janela, com tudo (a conta inclusive).
 const a=await setup();await a.entrar();
 await a.click(a.cell('r1','Pedido').querySelector('button[data-pr-pedido]'));
 const k=a.janela('pr-pedido');
 assert.equal(k.querySelector('[data-pr-gerar-um="r1"]').textContent,'Gerar conta');assert.ok(k.querySelector('[data-pr-bloco="incluir"]'));
});

test('M-751: the Reembolso column of Pedidos is the signed sum (red or green, "—" without) with the tip, and the whole cell opens "Reembolsos do pedido <nº>" — the list with Soma and the action of each row, and the block to include one',async()=>{
 const e=await setup(),d=e.d;
 await e.click('[data-pv-subaba="pedidos"]'); // M-792: a tela abre no Gerente
 const th=d.querySelector('table.pv-grid th[data-column="reembolso"]');assert.equal(th.title,'Soma dos reembolsos do pedido (subaba Reembolsos)');
 const cel=n=>e.listaRow(n).querySelector('td.pv-reembolso-celula');
 const neg=cel('2000016301250687'),pos=cel('2611SEMNUMERO'),sem=cel('261130KQCTTCRB');
 assert.deepEqual([neg.textContent,neg.querySelector('.pr-valor').className,e.css(neg.querySelector('.pr-valor')).color],['-70,00','pr-valor is-neg','rgb(220, 38, 38)']);
 assert.deepEqual([pos.textContent,pos.querySelector('.pr-valor').className],['15,00','pr-valor is-pos']);
 assert.equal(sem.textContent,'—');
 for(const c of [neg,pos,sem]){const b=c.querySelector('button.pv-link');assert.equal(b.title,'Soma dos reembolsos do pedido (subaba Reembolsos)');assert.equal(e.css(b).display,'block','a célula inteira');}
 // M-1050: o aria-label do botão com o nome da plataforma (o que a venda traz: "ML" no dublê) + o nº; a chave da leitura
 // (data-pv-reembolso-abrir) não muda.
 assert.equal(neg.querySelector('button').getAttribute('aria-label'),'Reembolsos do pedido ML 2000016301250687');assert.equal(neg.querySelector('button').dataset.pvReembolsoAbrir,'2000016301250687');
 // O clique não abre a ficha do pedido: abre a janela, que lê os reembolsos do pedido no DaVinci.
 e.r.itens.push(item('p1',{centro:'Mala',pedido:'2000016301250687',valor:-20,observacoes:'Manutenção · antigo',antigo:true,estado:'antigo',contas:'—'}),
  item('p2',{centro:'Mala',pedido:'2000016301250687',valor:-45.9,antigo:true,estado:'finalizado',contas:'Finalizado'}));
 e.r.itens.find(i=>i.id==='r3').pedido='2000016301250687';
 await e.click(neg.querySelector('button'));
 const j=e.janela('pr-pedido');
 assert.ok(j);assert.ok(d.querySelector('table.pv-grid'),'a lista segue atrás');
 assert.deepEqual(e.calls(`${ROTA}/pedido`,'GET').at(-1).params,{numero:'2000016301250687'});
 assert.equal(j.querySelector('h2').textContent,'Reembolsos do pedido 2000016301250687');assert.ok(j.querySelector('h2 .store-mark'));assert.equal(j.getAttribute('aria-label'),'Reembolsos do pedido Mercado Livre 2000016301250687');
 assert.equal(j.querySelector('[data-pr-sub]').textContent,'4 reembolsos · o novo que não foi pago pode ser estornado');
 assert.deepEqual([...j.querySelectorAll('.pr-tabela thead th')].map(h=>h.textContent),['Situação','Valor','Contas','Observações','']);
 // A ação: "Estornar" só no novo sem conta; nada com a conta aberta; "Pago" no Finalizado; "Antigo" no antigo.
 assert.deepEqual([...j.querySelectorAll('.pr-tabela tbody tr')].map(tr=>[tr.children[0].textContent,tr.children[1].textContent,tr.children[2].textContent,tr.children[4].textContent]),
  [['Manutenção','-1.234,56','Gerar conta','Estornar'],['Manutenção','-80,00','A pagar',''],['—','-20,00','—','Antigo'],['—','-45,90','Finalizado','Pago']]);
 assert.deepEqual([...j.querySelectorAll('.pr-tabela tfoot td')].slice(0,2).map(t=>t.textContent),['Soma','-1.380,46']);
 // 11/12/2026: na coluna Contas, "Gerar conta" e "A pagar" são cliques (a conta é gerada e estornada aqui).
 assert.deepEqual([...j.querySelectorAll('.pr-tabela tbody tr')].map(tr=>{const b=tr.children[2].querySelector('button.pv-link');return b?Object.keys(b.dataset)[0]:'';}),['prGerarUm','prContaUm','','']);
 const bloco=j.querySelector('[data-pr-bloco="incluir"]');
 assert.equal(bloco.querySelector('legend').textContent,'Incluir reembolso');
 assert.deepEqual([...bloco.querySelectorAll('.pr-campo>span')].map(s=>s.textContent),['Valor *','Vencimento *','Centro de custo','Observações *','Parceiro','Nome de quem recebe *','CPF ou CNPJ *','Forma *','Chave PIX *'],'14/12: sem o campo Situação; 15/12: com a conta');
 assert.equal(bloco.querySelector('[data-pr-campo="situacao"]'),null);
 assert.equal(bloco.querySelector('.is-lido output').textContent,'Mala','um centro só: só mostra');
 assert.deepEqual([...j.querySelectorAll('.form-footer button')].map(b=>b.textContent),['Cancelar','Incluir']);
 // Incluir pela janela: grava no pedido clicado, a janela lê de novo e a soma da página também.
 const somas=e.calls('/api/pedidos-venda/reembolso').length;
 await e.poe(j,'valor','10,00');await e.poe(j,'observacoes','x');await e.ir(j);
 assert.deepEqual(e.calls(ROTA,'POST').at(-1).body,{pedido:'2000016301250687',situacao_id:null,valor:'10,00',observacoes:'x',centro_custo_id:null,conta:{vencimento:e.w.__pr.hoje()}});
 // Incluído (15/12/2026): o reembolso já entra com a conta; a janela fica na lista do pedido, sem outra etapa.
 assert.equal(e.janela('pr-pedido'),j,'a janela fica');assert.equal(e.calls(`${ROTA}/n1/conta`).length,0);
 assert.equal(j.querySelector('[data-pr-sub]').textContent,'5 reembolsos · o novo que não foi pago pode ser estornado');
 assert.match(j.querySelector('[data-pr-feito]').textContent,/^Reembolso incluído: R\$ 10,00 em Contas › Receber para Mercado Livre, vencimento /);
 assert.equal(j.querySelector('[data-pr-conta-um="n1"]').textContent,'A receber');
 assert.equal(e.campo(j,'valor').value,'','o bloco limpo');assert.deepEqual([...j.querySelectorAll('.form-footer button')].map(b=>[b.textContent,b.disabled]),[['Cancelar',false],['Incluir',false]]);assert.equal(e.calls('/api/pedidos-venda/reembolso').length,somas+1,'a soma da lista lida de novo');
});

test('M-751: Estornar in the window asks first (Voltar returns to the list, Esc too) and takes the new unpaid reimbursement out; an order without any says "Sem reembolso: inclua abaixo"; different centres ask which',async()=>{
 const e=await setup(),d=e.d;
 await e.click('[data-pv-subaba="pedidos"]'); // M-792: a tela abre no Gerente
 const cel=n=>e.listaRow(n).querySelector('td.pv-reembolso-celula button');
 e.r.itens.push(item('p2',{centro:'Mala',pedido:'2000016301250687',valor:-45.9,antigo:true,estado:'finalizado',contas:'Finalizado'}));
 await e.click(cel('2000016301250687'));
 const j=e.janela('pr-pedido');
 await e.click(j.querySelector('[data-pr-estornar-um="r1"]'));
 assert.equal(j.querySelector('.pr-pergunta').textContent,'O reembolso ainda não foi pago: ele sai do pedido e da subaba Reembolsos. A soma da coluna Reembolso passa a -45,90.');
 assert.equal(j.querySelector('.pr-nota').textContent,'Manutenção · -1.234,56','M-833: a Situação no Estornar');
 assert.deepEqual([...j.querySelectorAll('.form-footer button')].map(b=>b.textContent),['Voltar','Estornar']);assert.equal(j.querySelector('.pr-tabela'),null);
 // Voltar e o Esc voltam para a lista da janela, sem fechar e sem apagar.
 await e.click(j.querySelector('[data-pr-voltar]'));assert.ok(j.querySelector('.pr-tabela'));
 await e.click(j.querySelector('[data-pr-estornar-um="r1"]'));
 const esc=new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true});j.dispatchEvent(esc);await settle();
 assert.equal(esc.defaultPrevented,true);assert.equal(e.janela('pr-pedido'),j,'o Esc volta, não fecha');assert.ok(j.querySelector('.pr-tabela'));assert.equal(e.calls(`${ROTA}/r1`,'DELETE').length,0);
 await e.click(j.querySelector('[data-pr-estornar-um="r1"]'));await e.ir(j);
 assert.equal(e.calls(`${ROTA}/r1`,'DELETE').length,1);
 assert.equal(j.querySelector('[data-pr-sub]').textContent,'1 reembolso · nada a estornar (só os novos não pagos)');
 assert.deepEqual([...j.querySelectorAll('.pr-tabela tbody tr')].map(tr=>tr.children[4].textContent),['Pago']);
 await e.click(j.querySelector('[data-pr-cancelar]'));assert.equal(e.janela('pr-pedido'),null);
 // Sem reembolso nenhum: a frase no lugar da lista e o bloco de incluir; centros diferentes pedem a escolha.
 e.r.doPedido.centros=[{id:'c-mala',nome:'Mala'},{id:'c-cel',nome:'Celular'}];e.r.itens=e.r.itens.filter(i=>i.id!=='r2');
 await e.click(cel('261130KQCTTCRB'));
 const v=e.janela('pr-pedido');
 assert.equal(v.querySelector('[data-pr-sub]').textContent,'Sem reembolso: inclua abaixo');assert.equal(v.querySelector('.pr-tabela'),null);
 assert.deepEqual([...e.campo(v,'centro_custo_id').options].map(o=>o.textContent),['Escolha…','Mala','Celular']);
 await e.type(e.campo(v,'valor'),'-5,00');await e.ir(v);
 assert.equal(e.erro(v),'Falta preencher: Centro de custo, Observações, Nome de quem recebe, CPF ou CNPJ, Chave PIX.');
 await e.poe(v,'centro_custo_id','c-cel');await e.poe(v,'observacoes','x');await e.poe(v,'agente','f-1');await e.ir(v);
 assert.deepEqual(e.calls(ROTA,'POST').at(-1).body,{pedido:'261130KQCTTCRB',situacao_id:null,valor:'-5,00',observacoes:'x',centro_custo_id:'c-cel',conta:{vencimento:e.w.__pr.hoje(),agente_id:'f-1'}});
 // O pedido que o DaVinci não acha: a janela diz e não deixa incluir.
 await e.click(v.querySelector('[data-pr-fechar]'));e.r.doPedido['2611SEMNUMERO']=404;
 await e.click(cel('2611SEMNUMERO'));
 const n=e.janela('pr-pedido');assert.equal(n.querySelector('.pr-aviso.is-erro').textContent,'Pedido não encontrado: confira o número.');assert.equal(n.querySelector('[data-pr-ir]').disabled,true);
});

test('15/12/2026 (botão Pago da Contas › Pagar): the paid reimbursement shows "Pago" with the day, with nothing to click — in the subaba and in the order window — and the bin says it stays',async()=>{
 const pago=item('pg',{centro:'Mala',pedido:'2000016301250687',valor:-91.2,estado:'pago',contas:'Pago',contas_dica:'Cliente Exemplo · pago em 15/12/2026 (não estorna)'});
 const e=await setup(),d=e.d;
 e.r.itens=[pago];
 await e.click('[data-pv-subaba="reembolsos"]');
 const cel=d.querySelector('tr[data-pr-linha="pg"] td.pr-contas');
 assert.equal(cel.textContent,'Pago');assert.equal(cel.querySelector('button'),null);
 assert.match(cel.outerHTML,/Cliente Exemplo · pago em 15\/12\/2026/);
 await e.click('[data-pv-subaba="pedidos"]');
 await e.click(e.listaRow('2000016301250687').querySelector('td.pv-reembolso-celula button'));
 const j=e.janela('pr-pedido');
 assert.deepEqual([...j.querySelectorAll('.pr-tabela tbody tr')].map(tr=>[tr.children[2].textContent,tr.children[4].textContent,tr.querySelectorAll('button').length]),[['Pago','',0]]);
 assert.equal(j.querySelector('[data-pr-sub]').textContent,'1 reembolso · nada a estornar (só os novos não pagos)');
});

test('M-752 + M-792: the old address of DaVinci opens Pedidos already on Reembolsos — by the message of the frame (only from the site itself and from the frame) and by ?subaba=reembolsos on the first load, which leaves the address; any other ?subaba= (or Reembolsos for who does not have it) opens straight on Pedidos',async()=>{
 const e=await setup({davinci:true});
 await e.mensagem({tipo:'erp-abrir-subaba',subaba:'reembolsos'},{postMessage(){}});await e.mensagem({tipo:'erp-abrir-subaba',subaba:'reembolsos'},e.pai,'https://outro.test');
 assert.equal(e.w.__pr.subaba(),'gerente','M-792: a tela abre no Gerente; a mensagem de fora não muda nada');
 await e.mensagem({tipo:'erp-abrir-subaba',subaba:'reembolsos'});
 assert.deepEqual(e.subabas(),['Gerente','Devolução','Logística','Manutenção','Pedidos','Reembolsos*']);assert.equal(e.calls(ROTA,'GET').length,1);assert.ok(e.d.querySelector('table[data-pr-grid]'));
 // M-792: entrar de novo em Pedidos pelo menu do DaVinci volta à subaba de entrada (o Gerente).
 await e.mensagem({tipo:'erp-entrou-pedidos'});assert.equal(e.w.__pr.subaba(),'gerente');
 // M-792: outro ?subaba= abre direto na Pedidos (a busca do pedido, como até hoje).
 await e.mensagem({tipo:'erp-abrir-subaba',subaba:'outra'});
 assert.equal(e.w.__pr.subaba(),'pedidos');assert.ok(e.d.getElementById('pv-bar'));
 // A primeira carga com ?subaba=reembolsos.
 const p=await setup({busca:'?embed=1&subaba=reembolsos'});
 assert.deepEqual(p.subabas(),['Gerente','Devolução','Logística','Manutenção','Pedidos','Reembolsos*']);assert.equal(p.w.location.search,'?embed=1');assert.match(p.w.location.hash,/^#orders/);
 // E com ?subaba=pedidos: a Pedidos (e o ?subaba= sai do endereço).
 const pp=await setup({busca:'?embed=1&subaba=pedidos'});
 assert.deepEqual(pp.subabas(),['Gerente','Devolução','Logística','Manutenção','Pedidos*','Reembolsos']);assert.equal(pp.w.location.search,'?embed=1');assert.ok(pp.d.getElementById('pv-bar'));
 // Quem só consulta a Pedidos não tem a subaba: fica na Pedidos (como até hoje, não no Gerente).
 const c=await setup({me:SO_PEDIDOS,busca:'?embed=1&subaba=reembolsos'});
 assert.equal(c.w.__pr.subaba(),'pedidos');assert.equal(c.calls(ROTA).length,0);
 // 15/12/2026: a equipe de venda não tem mais a subaba: o endereço antigo leva à lista de Pedidos, onde ela inclui.
 const q=await setup({me:EQUIPE,pode:{pode_editar:true,pode_conta:false},busca:'?embed=1&subaba=reembolsos'});
 assert.deepEqual(q.subabas(),['Manutenção','Pedidos*']);assert.equal(q.calls(ROTA,'GET').length,0);assert.ok(q.listaRow('2000016301250687').querySelector('td.pv-reembolso-celula button'));
 const m=await setup({me:EQUIPE,pode:{pode_editar:true,pode_conta:false},davinci:true});
 await m.mensagem({tipo:'erp-abrir-subaba',subaba:'reembolsos'});
 assert.deepEqual(m.subabas(),['Manutenção','Pedidos*']);
});

test('M-1050: o reembolso interno (pedido sem plataforma) abre "Reembolsos do pedido <nº>" sem símbolo, com o aria-label só com o nº',async()=>{
 const e=await setup();e.r.doPedido.plataforma=null;await e.entrar();
 await e.click('[data-pr-pedido="2000016301250687"]');const j=e.janela('pr-pedido');
 assert.equal(j.querySelector('h2').textContent,'Reembolsos do pedido 2000016301250687');assert.equal(j.querySelector('h2 .store-mark'),null);assert.equal(j.querySelector('h2 .pv-plataforma-inicial'),null);
 assert.equal(j.getAttribute('aria-label'),'Reembolsos do pedido 2000016301250687');
 assert.doesNotMatch(j.querySelector('h2').outerHTML,/Bling|310854/);
});
