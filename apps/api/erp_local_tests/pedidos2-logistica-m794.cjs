// M-794 (11/12/2026, pedido do dono): a subaba Logística da tela Pedidos do ERP, com as regras de status da Logística ›
// Status do DaVinci, no padrão da lista de Pedidos. Com as telas de verdade (os arquivos na ordem do index.html) num
// navegador de mentira (jsdom), como o pedidos2-reembolsos-m748.cjs. A lista, a busca, os filtros, o Layout e as páginas
// são da tela; o que grava (a célula, a caixinha, o Incluir, o Excluir, a junção e o 409 da M-793) é do DaVinci
// (routers/logistica.py): aqui, o que a tela manda e o que ela mostra.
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
const settle=async(n=12)=>{for(let i=0;i<n;i++)await new Promise(r=>setImmediate(r));};
const {fake}=require('./pedidos2_dubles.cjs');
const ORIGEM='http://127.0.0.1:8765',ROTA='/api/logistica/status',OPCOES='/api/logistica/opcoes';
const plain=v=>JSON.parse(JSON.stringify(v));
const resposta=(status,data)=>({ok:status<400,status,headers:{get:()=>null},json:async()=>plain(data),blob:async()=>new Blob([])});
const ADMIN={id:'u-adm',name:'adm',role:'admin',status:'active',permissions:{},stock_tags:[],erp:true,erp_movimentacao:false};
// O Pedidos de consulta (o Pedidos dos grupos), sem a Logística; com a Logística "ver"; com "ver" e "editar".
// M-1015 (17/12/2026): quem tem a linha Pedidos dos grupos também tem a Manutenção (pedidos_manutencao; o /me:
// erp_manutencao), como os grupos depois da migração 0687.
const SO_PEDIDOS={id:'u-ped',name:'so pedidos',role:'user',status:'active',permissions:{erp_pedidos:{view:true},pedidos_manutencao:{view:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,erp_manutencao:true,colunas:{}};
const LOG_VER={...SO_PEDIDOS,id:'u-lv',name:'logistica ver',permissions:{erp_pedidos:{view:true},pedidos_manutencao:{view:true},logistica:{view:true}}};
const LOG_EDITA={...SO_PEDIDOS,id:'u-le',name:'logistica edita',permissions:{erp_pedidos:{view:true},pedidos_manutencao:{view:true},logistica:{view:true,edit:true}}};
const SITUACOES=['Aguardando Cancelamento','Atendido','Em aberto','Em digitação','Pronto para envio'];
const id=n=>`00000000-0000-4000-8000-0000000007${String(n).padStart(2,'0')}`;
const regra=(n,o)=>({id:id(n),plataforma:null,status_plataforma:null,status_atual:null,localizacao_contem:null,alterar_status_bling:null,monitoramento:false,abrir_chamado:false,abrir_reembolso:false,
 mensagem_chamado:null,mensagem_bling:null,mensagem_threema:null,threema_recipients:null,avisos:[],anexos:[],created_by:null,created_at:'2026-12-01T10:00:00Z',updated_at:'2026-12-01T10:00:00Z',...o});
// Na ordem do DaVinci (o GET ordena só pelo Status plataforma; a tela ordena Status A–Z e, no empate, a Plataforma).
const REGRAS=[
 regra(1,{plataforma:'TikTok',status_plataforma:'Aguardando coleta',status_atual:'Aguardando Cancelamento;Em aberto;Em digitação',alterar_status_bling:'Atendido',monitoramento:true,mensagem_chamado:'não aparece'}),
 regra(2,{plataforma:'mercado livre',status_plataforma:'Aguardando coleta',status_atual:'em aberto',abrir_chamado:true}),
 regra(3,{plataforma:'Shopee Flex',status_plataforma:'Devolvido',localizacao_contem:'apreendido; extraviado',alterar_status_bling:'Aguardando Cancelamento',abrir_chamado:true}),
 regra(4,{plataforma:null,status_plataforma:'Cancelado'}),
 regra(5,{plataforma:'Shopee',status_plataforma:'Entregue',status_atual:'Atendido',monitoramento:true}),
];

async function setup(opts={}){
 const me=opts.me||ADMIN;
 const dom=new JSDOM(html.replace('<body>','<body data-erp-portao="1" class="embedded">'),{url:`${ORIGEM}/erp?embed=1#orders/store`,runScripts:'outside-only'});doms.add(dom);
 const w=dom.window,d=w.document;
 const r={regras:plain(opts.regras||REGRAS),patch:null,incluir:null,lote:null,flex:opts.flex===true};
 const rotas=({u,method,body})=>{
  const p=u.pathname;
  if(p==='/api/auth/me')return resposta(200,me);
  if(p==='/api/pedidos-consulta/lista')return resposta(200,{items:[],total:0,offset:0,limit:50,situations:{},opcoes:{plataformas:[],contas:[],equipes:[]}});
  if(p==='/api/flex/acesso')return r.flex?resposta(200,{ok:true,cidade:'São Bernardo do Campo',lote:'sp',pode_agir:true}):resposta(403,{});
  if(p===OPCOES)return resposta(200,{field_order:[],field_labels:{},field_options:{},status_bling_options:opts.situacoes||SITUACOES});
  if(p===ROTA&&method==='GET')return resposta(200,r.regras);
  if(p===ROTA&&method==='POST'){
   if(r.incluir)return resposta(...r.incluir);
   const nova=regra(90+r.regras.length,{...body,status_atual:(body.status_atual||[]).join(';')||null});r.regras.push(nova);return resposta(201,nova);
  }
  if(p===`${ROTA}/excluir-varios`){
   if(r.lote)return resposta(...r.lote);
   r.regras=r.regras.filter(x=>!body.ids.includes(x.id));return resposta(200,{excluidos:body.ids,recusados:[],notas:[]});
  }
  const um=p.match(/^\/api\/logistica\/status\/([0-9a-f-]{36})$/);
  if(um&&method==='PATCH'){
   if(r.patch)return resposta(...(typeof r.patch==='function'?r.patch(um[1],body):r.patch));
   const x=r.regras.find(y=>y.id===um[1]);Object.assign(x,body,'status_atual' in body?{status_atual:(body.status_atual||[]).join(';')||null}:{});
   return resposta(200,x);
  }
  return null;
 };
 const f=fake({rotas});
 w.crypto.randomUUID=randomUUID;w.HTMLElement.prototype.scrollIntoView=()=>{};w.scrollTo=()=>{};
 const st=d.createElement('style');st.textContent=realCss;d.head.append(st);
 w.fetch=(url,options)=>f.handle(url,options);
 w.eval(code+';window.__pl={barrados:()=>erpBarrados,subaba:()=>pvSubaba,pessoa:()=>erpPessoa};');
 await settle(20);
 const e={dom,w,d,f,r};
 e.calls=(p,m)=>f.calls.filter(c=>c.path===p&&(!m||c.method===m));
 e.subabas=()=>[...d.querySelectorAll('#pv-subabas [data-pv-subaba]')].map(b=>`${b.textContent}${b.classList.contains('active')?'*':''}`);
 e.entrar=async()=>{d.querySelector('[data-pv-subaba="logistica"]').click();await settle(20);};
 e.headers=()=>[...d.querySelectorAll('table[data-pl-grid] thead th:not(.pv-resto):not(.pv-pick)')].map(th=>th.textContent.trim());
 e.ids=()=>[...d.querySelectorAll('tr[data-pl-linha]')].map(tr=>tr.dataset.plLinha);
 e.row=n=>d.querySelector(`tr[data-pl-linha="${id(n)}"]`);
 e.cell=(n,label)=>{const i=e.headers().indexOf(label);assert.ok(i>=0,'coluna à vista: '+label);return [...e.row(n).querySelectorAll('td:not(.pv-pick):not(.pv-resto)')][i];};
 e.texto=(n,label)=>e.cell(n,label).textContent.trim();
 e.barra=()=>[...d.querySelectorAll('[data-pl-bar] > *')].map(el=>el.matches('.catalog-bar-search')?'Buscar':el.matches('.catalog-bar-end')?`[${el.textContent.trim()}]`:el.textContent.trim()).filter(Boolean);
 e.menu=async k=>{d.querySelector(`[data-pl-menu="${k}"]`).click();await settle();return d.querySelector(`[data-pl-menu-box="${k}"]`);};
 e.change=async(el,checked)=>{if(checked!==undefined)el.checked=checked;el.dispatchEvent(new w.Event('change',{bubbles:true}));await settle(20);};
 e.notice=()=>d.getElementById('notice').textContent;
 e.css=el=>w.getComputedStyle(el);
 return e;
}

test('M-794: the row is Gerente | Devolução | Logística | Manutenção | Pedidos | Reembolsos for the whole Pedidos; Logística reads the rules once (GET /api/logistica/status and /opcoes) and the order is Status plataforma A–Z, then Plataforma (the one without status last)',async()=>{
 const e=await setup();
 assert.deepEqual(e.subabas(),['Gerente*','Devolução','Logística','Manutenção','Pedidos','Reembolsos']);
 assert.equal(e.calls(ROTA,'GET').length,0,'fora da subaba, nada lido');
 await e.entrar();
 assert.deepEqual(e.subabas(),['Gerente','Devolução','Logística*','Manutenção','Pedidos','Reembolsos']);
 assert.equal(e.calls(ROTA,'GET').length,1);assert.equal(e.calls(OPCOES,'GET').length,1);
 assert.equal(e.calls(ROTA,'GET')[0].credentials,'same-origin');
 assert.deepEqual(e.ids(),[id(2),id(1),id(4),id(3),id(5)].sort((a,b)=>0)&&[id(2),id(1),id(4),id(3),id(5)]);
 assert.deepEqual(e.headers(),['Plataforma','Status plataforma','Situação','Localização','Nova situação','Monitorar','Chamado']);
 // Redesenhar não lê de novo.
 e.d.querySelector('[data-pl-menu="layout"]').click();await settle();e.d.querySelector('[data-pl-menu="layout"]').click();await settle();
 assert.equal(e.calls(ROTA,'GET').length,1);
});

test('M-794: the cells — Plataforma in the Logística spelling (Geral without), Situação and Localização as labels (Localização yellow), Nova situação; Monitorar and Chamado only the box, no Sim/Não; the 3 messages do not come; ALL text centered; the row hover of the Pedidos',async()=>{
 const e=await setup();await e.entrar();
 assert.equal(e.texto(2,'Plataforma'),'Mercado Livre');assert.equal(e.texto(4,'Plataforma'),'Geral');assert.equal(e.cell(4,'Plataforma').title,'Vale para todas as plataformas');
 assert.deepEqual([...e.cell(1,'Situação').querySelectorAll('.pl-etiqueta')].map(s=>s.textContent),['Aguardando Cancelamento','Em aberto','Em digitação']);
 assert.deepEqual([...e.cell(2,'Situação').querySelectorAll('.pl-etiqueta')].map(s=>s.textContent),['Em aberto'],'na grafia do catálogo do Bling');
 assert.equal(e.texto(4,'Situação'),'—');assert.equal(e.cell(4,'Situação').title,'Qualquer situação');
 assert.deepEqual([...e.cell(3,'Localização').querySelectorAll('.pl-etiqueta.is-localizacao')].map(s=>s.textContent),['apreendido','extraviado']);
 assert.equal(e.css(e.cell(3,'Localização').querySelector('.pl-etiqueta')).backgroundColor,'rgb(255, 251, 235)','amarela');
 assert.equal(e.texto(1,'Nova situação'),'Atendido');assert.equal(e.texto(2,'Nova situação'),'—');
 for(const [n,col,on] of [[1,'Monitorar',true],[2,'Monitorar',false],[2,'Chamado',true],[1,'Chamado',false]]){
  const td=e.cell(n,col);assert.equal(td.textContent.trim(),'',`${col}: só a caixinha`);assert.equal(td.querySelector('input[type=checkbox]').checked,on);
 }
 assert.doesNotMatch(e.d.querySelector('table[data-pl-grid]').textContent,/\b(Sim|Não)\b|não aparece/);
 for(const el of e.d.querySelectorAll('table[data-pl-grid] th:not(.pv-resto),table[data-pl-grid] td:not(.pv-resto)'))assert.equal(e.css(el).textAlign,'center',el.outerHTML.slice(0,60));
 assert.ok(e.d.querySelector('table[data-pl-grid]').classList.contains('pv-grid'));
});

test('M-794: the bar — Buscar status (all the columns; pasting the status of the order finds the rule), Plataforma ▾ and Status plataforma ▾ (several choices), Layout ▾, + Incluir and "N regras · N selecionadas"; no cards, Atualizar or Juntar repetidas; Excluir (N) only with marked rows',async()=>{
 const e=await setup();await e.entrar();const d=e.d;
 assert.deepEqual(e.barra(),['Buscar','Plataforma','Status plataforma','Layout','+ Incluir','[5 regras · 0 selecionadas]']);
 assert.doesNotMatch(d.querySelector('[data-pv-logistica]').textContent,/Atualizar|Juntar repetidas|Todas as regras|Quando vale|O que o sistema faz/);
 const q=d.querySelector('[data-pl-busca]');q.focus();
 q.value='aguardando coleta';q.dispatchEvent(new e.w.Event('input',{bubbles:true}));await settle();
 assert.deepEqual(e.ids(),[id(2),id(1)]);assert.equal(d.activeElement,d.querySelector('[data-pl-busca]'),'o foco fica na busca');
 q.value='';d.querySelector('[data-pl-busca]').value='extraviado';d.querySelector('[data-pl-busca]').dispatchEvent(new e.w.Event('input',{bubbles:true}));await settle();
 assert.deepEqual(e.ids(),[id(3)],'a Localização também');
 d.querySelector('[data-pl-busca]').value='';d.querySelector('[data-pl-busca]').dispatchEvent(new e.w.Event('input',{bubbles:true}));await settle();
 // Plataforma ▾: as plataformas das regras, A–Z, e "Geral (sem plataforma)" por último; várias escolhas.
 const box=await e.menu('plataforma');
 assert.deepEqual([...box.querySelectorAll('label')].map(l=>l.textContent),['Mercado Livre','Shopee','Shopee Flex','TikTok','Geral (sem plataforma)']);
 await e.change(box.querySelector('[value="Shopee"]'),true);await e.change(e.d.querySelector('[data-pl-menu-box="plataforma"] [value="TikTok"]'),true);
 assert.deepEqual(e.ids(),[id(1),id(5)]);assert.match(d.querySelector('[data-pl-menu="plataforma"]').textContent,/Plataforma \(2\)/);
 d.querySelector('[data-pl-nenhuma="plataforma"]').click();await settle();assert.equal(e.ids().length,5);
 d.querySelector('[data-pl-menu="plataforma"]').click();await settle();assert.equal(d.querySelector('[data-pl-menu-box]'),null,'o menu fecha');
 // Excluir (N): só com linha marcada.
 await e.change(d.querySelector(`[data-pl-pick="${id(4)}"]`),true);
 assert.deepEqual(e.barra(),['Buscar','Plataforma','Status plataforma','Layout','Excluir (1)','+ Incluir','[5 regras · 1 selecionada×]']);
 await e.change(d.querySelector('[data-pl-pick-todos]'),true);
 assert.match(d.querySelector('[data-pl-excluir]').textContent,/Excluir \(5\)/);
});

test('M-794: Layout — Marcar todas · Limpar · Ordem original; per column the box (show) and "Filtrar" (puts the filter of the column on the bar); Plataforma and Status plataforma come as filters; the choice is kept like the columns of the Pedidos',async()=>{
 const e=await setup();await e.entrar();const d=e.d;
 let box=await e.menu('layout');
 assert.match(box.querySelector('.catalog-bar-menu-head').textContent,/Marcar todas·LimparOrdem original|Marcar todas\s*·\s*Limpar\s*·\s*Ordem original/);
 assert.deepEqual([...box.querySelectorAll('[data-pl-layout-linha]')].map(r=>[r.querySelector('label').textContent,r.querySelector('[data-pl-coluna]').checked,r.querySelector('[data-pl-filtrar]').textContent]),
  [['Plataforma',true,'Na barra'],['Status plataforma',true,'Na barra'],['Situação',true,'Filtrar'],['Localização',true,'Filtrar'],['Nova situação',true,'Filtrar'],['Monitorar',true,'Filtrar'],['Chamado',true,'Filtrar']]);
 // Filtrar a Monitorar: o filtro vai para a barra (Ligado/Desligado).
 box.querySelector('[data-pl-filtrar="monitorar"]').click();await settle();
 assert.deepEqual(e.barra().slice(0,4),['Buscar','Plataforma','Status plataforma','Monitorar']);
 assert.equal(e.w.localStorage.getItem('erp.pedidos2.logistica.filtros'),JSON.stringify(['plataforma','status_plataforma','monitorar']));
 d.querySelector('[data-pl-menu="monitorar"]').click();await settle();
 await e.change(d.querySelector('[data-pl-menu-box="monitorar"] [value="sim"]'),true);
 assert.deepEqual(e.ids(),[id(1),id(5)]);
 // Tirar o filtro da barra solta o que ele filtrava.
 (await e.menu('layout')).querySelector('[data-pl-filtrar="monitorar"]').click();await settle();
 assert.equal(e.ids().length,5);assert.ok(!e.barra().includes('Monitorar'));
 // Esconder a Localização: a coluna sai da tabela e a escolha fica guardada.
 box=d.querySelector('[data-pl-menu-box="layout"]');
 await e.change(box.querySelector('[data-pl-coluna="localizacao"]'),false);
 assert.ok(!e.headers().includes('Localização'));assert.ok(d.querySelector('[data-pl-menu="layout"]').classList.contains('is-filtered'));
 assert.equal(JSON.parse(e.w.localStorage.getItem('erp.pedidos2.logistica.colunas')).localizacao,false);
 d.querySelector('[data-pl-layout-todas]').click();await settle();assert.equal(e.headers().length,7);
});

test('M-794: editing — a click on the cell edits like Logística › Status (list in Plataforma and Nova situação, text in Status plataforma and Localização, the Bling boxes in Situação); the box saves at once; after saving the list is read again; the avisos of the answer show',async()=>{
 const e=await setup();await e.entrar();const d=e.d;
 // Plataforma: a lista da Logística (sem o Flex para quem não o vê) + o valor antigo.
 e.cell(4,'Plataforma').click();await settle();
 const sel=e.cell(4,'Plataforma').querySelector('select[data-pl-editor="plataforma"]');
 assert.deepEqual([...sel.options].map(o=>o.textContent),['Geral (todas)','Mercado Livre','Shopee','Amazon','TikTok','Temu']);
 assert.equal(d.activeElement,sel);
 sel.value='Amazon';await e.change(sel);
 assert.deepEqual(e.calls(`${ROTA}/${id(4)}`,'PATCH').map(c=>c.body),[{plataforma:'Amazon'}]);
 assert.equal(e.calls(ROTA,'GET').length,2,'releu a lista');assert.equal(e.texto(4,'Plataforma'),'Amazon');
 e.cell(3,'Plataforma').click();await settle();
 assert.deepEqual([...e.cell(3,'Plataforma').querySelectorAll('option')].map(o=>o.value).slice(-1),['Shopee Flex'],'o valor fora da lista continua');
 d.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await settle();
 assert.equal(e.calls(`${ROTA}/${id(3)}`,'PATCH').length,0);
 // Status plataforma: texto; Enter grava; o mesmo valor não grava.
 e.cell(5,'Status plataforma').click();await settle();
 let inp=e.cell(5,'Status plataforma').querySelector('input[data-pl-editor]');
 inp.value='Entregue ao comprador';inp.dispatchEvent(new e.w.Event('input',{bubbles:true}));
 inp.dispatchEvent(new e.w.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));await settle(20);
 assert.deepEqual(e.calls(`${ROTA}/${id(5)}`,'PATCH').map(c=>c.body),[{status_plataforma:'Entregue ao comprador'}]);
 // Situação: as caixinhas das situações do Bling; Gravar manda a lista.
 e.cell(2,'Situação').click();await settle();
 const caixas=e.cell(2,'Situação').querySelectorAll('[data-pl-situacao]');
 assert.deepEqual([...caixas].map(c=>[c.dataset.plSituacao,c.checked]),SITUACOES.map(s=>[s,s==='Em aberto']));
 await e.change(e.cell(2,'Situação').querySelector('[data-pl-situacao="Atendido"]'),true);
 e.cell(2,'Situação').querySelector('[data-pl-situacao-gravar]').click();await settle(20);
 assert.deepEqual(e.calls(`${ROTA}/${id(2)}`,'PATCH').map(c=>c.body),[{status_atual:['Atendido','Em aberto']}]);
 // A caixinha grava na hora, com o aviso que a resposta trouxer (M-793).
 e.r.patch=(rid,body)=>[200,{...e.r.regras.find(x=>x.id===rid),...body,avisos:['Situação Em aberto acrescentada na regra existente (Mercado Livre · Aguardando coleta).']}];
 await e.change(e.cell(1,'Chamado').querySelector('input'),true);
 assert.deepEqual(e.calls(`${ROTA}/${id(1)}`,'PATCH').map(c=>c.body),[{abrir_chamado:true}]);
 assert.equal(e.notice(),'Situação Em aberto acrescentada na regra existente (Mercado Livre · Aguardando coleta).');
});

test('M-794: the 409 of the rule that contradicts another (M-793) shows detail.message, not only the code; the list is read again and nothing else changes',async()=>{
 const e=await setup();await e.entrar();const d=e.d;
 const MSG='Já existe regra para TikTok · Aguardando coleta · Situação Em aberto que faz outra coisa. Ajuste a existente.';
 e.r.patch=[409,{detail:{code:'logistica_status_contradiz',message:MSG,id:id(1)}}];
 e.cell(2,'Nova situação').click();await settle();
 const sel=e.cell(2,'Nova situação').querySelector('select[data-pl-editor="nova"]');
 assert.deepEqual([...sel.options].map(o=>o.textContent),['— não altera —',...SITUACOES]);
 sel.value='Pronto para envio';await e.change(sel);
 assert.equal(e.notice(),MSG);assert.ok(d.getElementById('notice').classList.contains('error'));
 assert.equal(e.texto(2,'Nova situação'),'—','a regra ficou como estava');
 // No Incluir, o 409 fica na janela.
 e.r.incluir=[409,{detail:{code:'logistica_status_contradiz',message:MSG,id:id(1)}}];
 d.querySelector('[data-pl-incluir]').click();await settle();
 const j=d.querySelector('dialog.pl-dialog');
 j.querySelector('[data-pl-novo="status_plataforma"]').value='Aguardando coleta';
 j.querySelector('[data-pl-ir]').click();await settle(20);
 assert.equal(j.querySelector('.p2-dialog-error').textContent,MSG);assert.ok(j.isConnected);
});

test('M-794: + Incluir sends the form of Logística › Status (POST /api/logistica/status) and reads the list again (the answer can be the rule it was joined into); Excluir asks and uses POST /status/excluir-varios',async()=>{
 const e=await setup();await e.entrar();const d=e.d;
 d.querySelector('[data-pl-incluir]').click();await settle();
 let j=d.querySelector('dialog.pl-dialog');
 j.querySelector('[data-pl-ir]').click();await settle();
 assert.equal(j.querySelector('.p2-dialog-error').textContent,'Digite o Status plataforma.');assert.equal(e.calls(ROTA,'POST').length,0);
 j.querySelector('[data-pl-novo="plataforma"]').value='Amazon';
 j.querySelector('[data-pl-novo="status_plataforma"]').value='  Enviado  ';
 j.querySelector('[data-pl-novo-situacao][value="Em aberto"]').checked=true;
 j.querySelector('[data-pl-novo-caixa="monitoramento"]').checked=true;
 j.querySelector('[data-pl-ir]').click();await settle(20);
 assert.deepEqual(e.calls(ROTA,'POST').map(c=>c.body),[{plataforma:'Amazon',status_plataforma:'Enviado',status_atual:['Em aberto'],localizacao_contem:null,alterar_status_bling:null,
  monitoramento:true,abrir_chamado:false,abrir_reembolso:false,mensagem_chamado:null,mensagem_bling:null,mensagem_threema:null}]);
 assert.equal(d.querySelector('dialog.pl-dialog'),null);assert.equal(e.notice(),'Regra incluída.');
 assert.equal(e.calls(ROTA,'GET').length,2);assert.equal(e.ids().length,6);
 // Excluir: pergunta antes; manda os marcados.
 await e.change(d.querySelector(`[data-pl-pick="${id(4)}"]`),true);await e.change(d.querySelector(`[data-pl-pick="${id(5)}"]`),true);
 d.querySelector('[data-pl-excluir]').click();await settle();
 j=d.querySelector('dialog.pl-dialog');assert.match(j.textContent,/Excluir 2 regras marcadas\?/);
 assert.equal(e.calls(`${ROTA}/excluir-varios`).length,0,'nada sai antes de confirmar');
 j.querySelector('[data-pl-ir]').click();await settle(20);
 assert.deepEqual(e.calls(`${ROTA}/excluir-varios`,'POST').map(c=>c.body),[{ids:[id(4),id(5)]}]);
 assert.equal(e.notice(),'2 regras excluídas');assert.equal(e.ids().length,4);assert.equal(d.querySelector('[data-pl-excluir]'),null);
});

test('M-794: the Pedidos of consulta — Logística only for who has the Logística "ver" in the groups; without "editar" only reading (no + Incluir, no Excluir, the cells do not open, the boxes locked); the access fence lets out only the Logística routes of the rules, by METHOD (review: "ver" does not send the Incluir)',async()=>{
 // Sem a Logística nos grupos: a subaba não aparece e nada da Logística sai.
 // M-823 (Eduardo 12/12/2026): o Gerente é só do administrador: o Pedidos de consulta sem a subaba Gerente (até 12/12 tinha).
 const sem=await setup({me:SO_PEDIDOS});
 assert.deepEqual(sem.subabas().map(s=>s.replace('*','')),['Manutenção','Pedidos']);assert.equal(sem.w.__pl.pessoa().logistica,false);
 // Só "ver": lê, não grava.
 const v=await setup({me:LOG_VER});
 assert.deepEqual(v.subabas().map(s=>s.replace('*','')),['Logística','Manutenção','Pedidos']);
 await v.entrar();
 assert.equal(v.calls(ROTA,'GET').length,1);assert.deepEqual([...v.w.__pl.barrados()],[]);
 assert.deepEqual(v.barra(),['Buscar','Plataforma','Status plataforma','Layout','[5 regras · 0 selecionadas]']);
 v.cell(4,'Plataforma').click();await settle();assert.equal(v.d.querySelector('[data-pl-editor]'),null);
 assert.ok(v.cell(1,'Monitorar').querySelector('input').disabled);
 await v.change(v.d.querySelector(`[data-pl-pick="${id(4)}"]`),true);assert.equal(v.d.querySelector('[data-pl-excluir]'),null);
 assert.equal(v.calls(`${ROTA}/${id(4)}`).length,0);
 // A cerca de quem só tem "ver" (revisão da M-794): lê; o Incluir, a célula, o Excluir e o Flex não saem.
 assert.equal(v.calls('/api/flex/acesso').length,0);
 const saida=(e,url,method='GET')=>e.w.fetch(url,{method,headers:{'Content-Type':'application/json'},body:method==='GET'?undefined:'{}'}).then(()=>'saiu',()=>'barrada');
 assert.equal(await saida(v,ROTA),'saiu');assert.equal(await saida(v,OPCOES),'saiu');
 assert.equal(await saida(v,ROTA,'POST'),'barrada');
 assert.equal(await saida(v,`${ROTA}/${id(4)}`,'PATCH'),'barrada');
 assert.equal(await saida(v,`${ROTA}/excluir-varios`,'POST'),'barrada');
 assert.equal(await saida(v,'/api/flex/acesso'),'barrada');
 assert.deepEqual(v.calls(ROTA,'POST').length,0);
 // "ver" e "editar": grava; o Flex é lido uma vez, como a Logística do DaVinci (aqui ele responde 403: sem o Flex).
 const ed=await setup({me:LOG_EDITA});await ed.entrar();
 ed.cell(4,'Plataforma').click();await settle();
 const sel=ed.cell(4,'Plataforma').querySelector('select');sel.value='Shopee';await ed.change(sel);
 assert.deepEqual(ed.calls(`${ROTA}/${id(4)}`,'PATCH').map(c=>c.body),[{plataforma:'Shopee'}]);
 await ed.change(ed.d.querySelector(`[data-pl-pick="${id(5)}"]`),true);ed.d.querySelector('[data-pl-excluir]').click();await settle();
 ed.d.querySelector('dialog.pl-dialog [data-pl-ir]').click();await settle(20);
 assert.deepEqual(ed.calls(`${ROTA}/excluir-varios`,'POST').length,1);
 assert.deepEqual([...ed.w.__pl.barrados()],[]);assert.equal(ed.calls('/api/flex/acesso').length,1);
 ed.cell(3,'Plataforma').click();await settle();
 // Sem o Flex: a lista não ganha o "Mercado Livre Flex" (nenhuma regra o tem; o valor antigo de uma regra fica só nela).
 assert.ok(![...ed.cell(3,'Plataforma').querySelectorAll('option')].some(o=>o.textContent==='Mercado Livre Flex'));
 // A cerca: as rotas das regras saem, cada uma com o seu método; as outras da Logística, não.
 assert.equal(await saida(ed,'/api/logistica/status/repetidas'),'barrada');
 assert.equal(await saida(ed,`${ROTA}/${id(4)}`,'DELETE'),'barrada');
 assert.equal(await saida(ed,`${ROTA}/excluir-varios`),'barrada');
 assert.equal(await saida(ed,OPCOES,'POST'),'barrada');
 // Com o Flex (o /api/flex/acesso responde 200): Shopee Flex e Mercado Livre Flex também na consulta.
 const fx=await setup({me:LOG_EDITA,flex:true});await fx.entrar();await settle(20);
 fx.cell(4,'Plataforma').click();await settle();
 assert.deepEqual([...fx.cell(4,'Plataforma').querySelectorAll('option')].map(o=>o.textContent).slice(-2),['Shopee Flex','Mercado Livre Flex']);
 // A Logística sem a tela Pedidos (o /me sem erp_pedidos): nada da Logística sai.
 const semPedidos=await setup({me:{...LOG_EDITA,erp_pedidos:false}});
 assert.equal(await saida(semPedidos,ROTA),'barrada');
});

test('M-794: who sees the Flex (whole Pedidos, GET /api/flex/acesso 200) also has Shopee Flex and Mercado Livre Flex in Plataforma',async()=>{
 const e=await setup({flex:true});await e.entrar();
 e.cell(4,'Plataforma').click();await settle();
 assert.deepEqual([...e.cell(4,'Plataforma').querySelectorAll('option')].map(o=>o.textContent),['Geral (todas)','Mercado Livre','Shopee','Amazon','TikTok','Temu','Shopee Flex','Mercado Livre Flex']);
});

test('M-794 (review): the open text cell is saved by the click that leaves it — on another subaba, on a box of the same row (both saved, one after the other) or after the button is released with no click; the click still works',async()=>{
 const e=await setup();await e.entrar();
 const {d,w}=e;
 const abre=async(n,col,texto)=>{e.cell(n,col).click();await settle();const ed=d.querySelector('[data-pl-editor]');ed.value=texto;ed.dispatchEvent(new w.Event('input',{bubbles:true}));await settle();return ed;};
 // Como o mouse: aperta (o foco sai do campo), solta e clica (o ponteiro com número, como o do navegador).
 const pe=(tipo,botoes)=>{const ev=new w.Event(tipo,{bubbles:true});Object.defineProperty(ev,'pointerId',{value:1});Object.defineProperty(ev,'buttons',{value:botoes});return ev;};
 const aperta=async el=>{el.dispatchEvent(pe('pointerdown',1));d.activeElement?.blur?.();await settle(2);};
 const solta=el=>el.dispatchEvent(pe('pointerup',0));
 const mouse=async el=>{await aperta(el);solta(el);el.click();await settle(20);};
 // 1) Localização aberta e o clique na subaba Pedidos: grava e a subaba troca.
 await abre(4,'Localização','extraviado');
 await mouse(d.querySelector('[data-pv-subaba="pedidos"]'));
 assert.deepEqual(e.calls(`${ROTA}/${id(4)}`,'PATCH').map(c=>c.body),[{localizacao_contem:'extraviado'}]);
 assert.ok(d.querySelector('[data-pv-subaba="pedidos"]').classList.contains('active'));
 await e.entrar();
 // 2) Status plataforma aberta e o clique na caixinha Monitorar da MESMA regra: as duas gravações, uma depois da outra.
 await abre(5,'Status plataforma','Entregue ao cliente');
 const caixa=e.cell(5,'Monitorar').querySelector('input');
 await aperta(caixa);solta(caixa);caixa.click();await settle(40);
 assert.deepEqual(e.calls(`${ROTA}/${id(5)}`,'PATCH').map(c=>c.body),[{status_plataforma:'Entregue ao cliente'},{monitoramento:false}]);
 assert.equal(d.querySelector('[data-pl-editor]'),null);
 // 3) Sem clique (soltou fora): o soltar do botão grava.
 await abre(1,'Localização','na agência');
 await aperta(d.body);solta(d.body);await new Promise(r=>setTimeout(r,5));await settle(20);
 assert.deepEqual(e.calls(`${ROTA}/${id(1)}`,'PATCH').map(c=>c.body),[{localizacao_contem:'na agência'}]);
 // O teclado continua: Tab (o foco sai sem o mouse) grava.
 const ed=await abre(3,'Localização','avariado');ed.focus();ed.blur();await new Promise(r=>setTimeout(r,5));await settle(20);
 assert.deepEqual(e.calls(`${ROTA}/${id(3)}`,'PATCH').map(c=>c.body),[{localizacao_contem:'avariado'}]);
});

test('M-794 (review): in the Pedidos of consulta the Flex read of the subaba goes with its own mark; the general Flex read (flex-tab.js) stays out of the fence (the Envio panel and the Situação menu of the list do not turn on the Flex)',async()=>{
 const LOG_EDITA_FLEX={id:'u-lef',name:'logistica edita',role:'user',status:'active',permissions:{erp_pedidos:{view:true},pedidos_manutencao:{view:true},logistica:{view:true,edit:true}},stock_tags:['pi'],erp:false,erp_movimentacao:false,erp_produtos:false,erp_pedidos:true,erp_manutencao:true,colunas:{}};
 const e=await setup({me:LOG_EDITA_FLEX,flex:true});await e.entrar();await settle(20);
 const lidas=e.calls('/api/flex/acesso');
 assert.equal(lidas.length,1);assert.equal(lidas[0].headers['X-DaVinci-Logistica-Plataformas'],'1');
 // Sem a marca, a cerca barra (é a leitura do flex-tab.js).
 const geral=await e.w.fetch('/api/flex/acesso',{headers:{Accept:'application/json'}}).then(()=>'saiu',()=>'barrada');
 assert.equal(geral,'barrada');
 assert.equal(e.calls('/api/flex/acesso').length,1);
});

test('M-794 (review 3): another cell of a rule that is still saving opens when the save ends; the queued change of a rule the M-793 joined into another goes to the one that stayed; selecting the text by dragging out of the field does not close it',async()=>{
 const e=await setup();await e.entrar();
 const {d,w,f}=e;
 const pe=(tipo,botoes)=>{const ev=new w.Event(tipo,{bubbles:true});Object.defineProperty(ev,'pointerId',{value:1});Object.defineProperty(ev,'buttons',{value:botoes});return ev;};
 const clica=async(el,soltaEm=el)=>{el.dispatchEvent(pe('pointerdown',1));if(!el.closest('[data-pl-editor]'))d.activeElement?.blur?.();await settle(2);soltaEm.dispatchEvent(pe('pointerup',0));soltaEm.click();await settle(20);};
 const abre=async(n,col,texto)=>{e.cell(n,col).click();await settle();const ed=d.querySelector('[data-pl-editor]');ed.value=texto;ed.dispatchEvent(new w.Event('input',{bubbles:true}));await settle();return ed;};
 const espera=()=>new Promise(r=>setTimeout(r,5));
 // 1) A Localização da regra 2 aberta; o clique no Status plataforma da MESMA regra, com a gravação presa: abre depois.
 f.hold(`${ROTA}/${id(2)}`);
 await abre(2,'Localização','correio');
 await clica(e.cell(2,'Status plataforma'));
 assert.equal(d.querySelector('[data-pl-editor]'),null,'gravando: ainda não abre');
 f.release(`${ROTA}/${id(2)}`);await espera();await settle(40);
 assert.deepEqual(e.calls(`${ROTA}/${id(2)}`,'PATCH').map(c=>c.body),[{localizacao_contem:'correio'}]);
 assert.equal(d.querySelector('[data-pl-editor]')?.dataset.plEditor,'status_plataforma');
 d.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));await settle();
 // 1b) Mas se a pessoa faz outra coisa antes de a gravação terminar (abre o Layout), a célula não abre por cima.
 f.hold(`${ROTA}/${id(2)}`);
 await abre(2,'Localização','correio 2');
 await clica(e.cell(2,'Status plataforma'));
 await clica(d.querySelector('[data-pl-menu="layout"]'));
 assert.ok(d.querySelector('[data-pl-menu-box="layout"]'),'o Layout abriu');
 f.release(`${ROTA}/${id(2)}`);await espera();await settle(40);
 assert.equal(d.querySelector('[data-pl-editor]'),null,'a célula pedida antes não abre');
 assert.ok(d.querySelector('[data-pl-menu-box="layout"]'),'o Layout continua aberto');
 await clica(d.querySelector('[data-pl-menu="layout"]'));
 // 2) A junção (M-793) tira a regra 2: a caixinha que esperava vai para a regra que ficou (a 1).
 e.r.patch=(pid,body)=>pid===id(2)?[200,{...e.r.regras.find(x=>x.id===id(1)),id:id(1),removidas:[id(2)],avisos:['Situação acrescentada na regra existente.']}]:[200,{...e.r.regras.find(x=>x.id===pid),...body,avisos:[],removidas:[]}];
 f.hold(`${ROTA}/${id(2)}`);
 await abre(2,'Localização','agência');
 const caixa=e.cell(2,'Chamado').querySelector('input');await clica(caixa);
 f.release(`${ROTA}/${id(2)}`);await espera();await settle(40);
 assert.deepEqual(e.calls(`${ROTA}/${id(2)}`,'PATCH').map(c=>c.body).slice(-1),[{localizacao_contem:'agência'}]);
 assert.deepEqual(e.calls(`${ROTA}/${id(2)}`,'PATCH').map(c=>c.body.localizacao_contem),['correio','correio 2','agência'],'a caixinha não vai para a regra que saiu');
 assert.deepEqual(e.calls(`${ROTA}/${id(1)}`,'PATCH').map(c=>Object.keys(c.body)),[['abrir_chamado']]);
 e.r.patch=null;
 // 3) Marcar o texto arrastando e soltar fora do campo: a célula continua aberta e nada grava.
 const antes=f.calls.filter(c=>c.method==='PATCH').length;
 const ed=await abre(3,'Localização','avariado');ed.focus();
 await clica(ed,e.row(3));
 await espera();await settle(20);
 assert.equal(d.querySelector('[data-pl-editor]')?.dataset.plEditor,'localizacao');
 assert.equal(f.calls.filter(c=>c.method==='PATCH').length,antes);
});

test('M-1054: a subaba Logística não escreve "Bling" — o + Incluir mostra "Mensagem no pedido" (o campo grava mensagem_bling como hoje); sem as situações, as notas da janela e da célula Situação dizem "situações do pedido"',async()=>{
 const e=await setup();await e.entrar();const d=e.d;
 d.querySelector('[data-pl-incluir]').click();await settle();
 let j=d.querySelector('dialog.pl-dialog');
 const rotulos=[...j.querySelectorAll('.pr-campo>span')].map(x=>x.textContent);
 assert.ok(rotulos.includes('Mensagem no pedido'));assert.ok(!rotulos.includes('Mensagem Bling'));
 assert.ok(j.querySelector('.pr-campo:has(>[data-pl-novo="mensagem_bling"])>span')?.textContent==='Mensagem no pedido','o rótulo é o do campo mensagem_bling');
 assert.doesNotMatch(j.textContent,/Bling/);
 j.querySelector('[data-pl-novo="status_plataforma"]').value='Enviado';j.querySelector('[data-pl-novo="mensagem_bling"]').value='oi';
 j.querySelector('[data-pl-ir]').click();await settle(20);
 assert.equal(e.calls(ROTA,'POST').at(-1).body.mensagem_bling,'oi','grava igual');
 assert.doesNotMatch(d.getElementById('content').textContent,/Bling/);
 // Sem as situações (a lista ainda não chegou): as duas notas.
 const v=await setup({situacoes:[]});await v.entrar();
 v.d.querySelector('[data-pl-incluir]').click();await settle();
 j=v.d.querySelector('dialog.pl-dialog');
 assert.equal(j.querySelector('.pl-novo-situacoes .pr-nota').textContent,'As situações do pedido ainda não chegaram.');assert.doesNotMatch(j.textContent,/Bling/);
 j.querySelector('[data-pl-cancelar],[data-pl-fechar]')?.click();j.close?.();j.remove();await settle();
 v.cell(4,'Situação').click();await settle();
 assert.equal(v.cell(4,'Situação').querySelector('.catalog-bar-note').textContent,'Carregando as situações do pedido…');
 assert.doesNotMatch(v.d.getElementById('content').textContent,/Bling/);
});
