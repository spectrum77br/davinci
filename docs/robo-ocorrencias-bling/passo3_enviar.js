// De volta a app.hadken.com: manda ao ERP o que foi lido, em lotes, e limpa window.name.
const saida = JSON.parse(window.name || '{}');
if (saida.oc !== 'lidos') throw new Error('window.name sem o resultado da leitura');
const soma = {pedidos: 0, novas: 0, iguais: 0, recusados: 0, falhas_de_leitura: saida.falhas.length};
for (let i = 0; i < saida.pedidos.length; i += 300) {
  const r = await fetch('/api/erp-local/bling-ocorrencias', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-ERP-Local': '1'}, body: JSON.stringify({pedidos: saida.pedidos.slice(i, i + 300)})});
  const d = await r.json().catch(() => ({}));
  if (r.ok) { soma.pedidos += d.pedidos; soma.novas += d.novas; soma.iguais += d.iguais; } else { soma.recusados += 1; soma.motivo = d.code || r.status; }
}
if (!soma.recusados) window.name = '';
soma;
