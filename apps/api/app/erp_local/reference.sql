-- Curated projection only. No credentials, customer identity or addresses.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '25s';
SET LOCAL lock_timeout = '2s';
WITH recent_ids AS (
 SELECT bling_id FROM davinci.bling_orders
 WHERE data >= current_timestamp - interval '30 days' AND bling_id IS NOT NULL
 GROUP BY bling_id ORDER BY max(data) DESC, bling_id DESC LIMIT 10000
), order_rows AS (
 SELECT o.* FROM davinci.bling_orders o JOIN recent_ids r USING(bling_id)
), grouped_orders AS (
 SELECT bling_id::text AS id, max(numero) AS number, max(numeroloja) AS store_number,
 max(data) AS date, max(loja) AS store, max(situacao) AS situation,
 max(total)::text AS total, max(updated_at) AS updated_at,
 count(DISTINCT situacao)>1 AS conflicting_situations,
 json_agg(json_build_object('sku',item_codigo,'product_id',item_produto_id::text,
 'name',item_descricao,'quantity',item_quantidade,'unit_price',itemvalor::text)
 ORDER BY item_index,id) AS items
 FROM order_rows GROUP BY bling_id
)
SELECT json_build_object(
 'version',1,'source','davinci_mirror','read_only',current_setting('transaction_read_only'),
 'captured_at',current_timestamp,
 'coverage',json_build_object(
   'products_total',(SELECT count(*) FROM davinci.products),
   'orders_total',(SELECT count(DISTINCT bling_id) FROM davinci.bling_orders),
   'orders_eligible',(SELECT count(DISTINCT bling_id) FROM davinci.bling_orders
       WHERE data>=current_timestamp-interval '30 days'),
   'orders_window_days',30,'orders_limit',10000,
   'links_total',(SELECT count(*) FROM davinci.product_links),'links_limit',400000,
   'variacoes_total',(SELECT count(*) FROM davinci.listing_variations),'variacoes_limit',400000),
 'products',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT id::text,bling_product_id::text,sku,name,formato,situacao,
   stock,reserved_stock,saldo_fisico,saldo_virtual_total,
   price::text,cost_price::text,bling_cost_price::text,updated_at
   FROM davinci.products ORDER BY sku,id) t),
 'components',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT id::text,kit_bling_product_id::text,component_bling_product_id::text,
   quantidade::text AS quantity,synced_at FROM davinci.bling_kit_components
   ORDER BY kit_bling_product_id,component_bling_product_id) t),
 'orders',(SELECT coalesce(json_agg(t),'[]') FROM grouped_orders t),
 'links',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT id::text,product_id::text,integration_id::text,platform::text,
   external_id,variation_id,external_sku,listing_title,stock,price::text,
   last_sync_status::text,last_sync_at,updated_at,
   origem,origem_em,auto_anterior_product_id::text,estoque_virtual_ligado,estoque_virtual,
   morto_desde,listing_type
   FROM davinci.product_links ORDER BY id LIMIT 400000) t),
 'variacoes',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT id::text,integration_id::text,platform::text,external_id,variation_id,sku_loja,
   titulo,variacao_nome,estoque_loja,status,status_loja,sumiu_em,variacoes_nao_lidas,asin,visto_em
   FROM davinci.listing_variations ORDER BY id LIMIT 400000) t),
 'desfeitos',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT id::text,integration_id::text,platform::text,external_id,variation_id,
   auto_anterior_product_id::text
   FROM davinci.vinculo_desfeito ORDER BY id) t),
 'sem_vinculo_lista',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT l.id::text,l.integration_id::text,l.platform::text,l.external_id,l.sku,l.title,
   l.stock,l.status::text,l.listing_type,l.imported_at
   FROM davinci.listings l
   WHERE l.platform::text<>'bling' AND l.imported_at>=current_timestamp-interval '30 days'
   AND NOT (l.platform::text='tiktok'
     AND upper(coalesce(l.raw_data->>'status','')) IN ('DRAFT','FAILED'))
   AND NOT EXISTS (SELECT 1 FROM davinci.listing_variations v
     WHERE v.integration_id=l.integration_id)
   AND NOT EXISTS (SELECT 1 FROM davinci.product_links pl
     WHERE pl.integration_id=l.integration_id AND pl.platform=l.platform
     AND pl.morto_desde IS NULL
     AND (pl.external_id=l.external_id
       OR (pl.platform::text='shopee' AND pl.external_id ~ '^\d+_\d+$'
         AND split_part(pl.external_id,'_',1)=l.external_id)))
   ORDER BY l.id) t),
 'teams','[]'::json,
 'integrations',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT id::text,platform::text,name,status,token_expires_at,last_test_at,
   last_test_ok,archived_at,vacation_mode,bling_loja_id::text,
   octet_length(credentials)>0 AS credentials_present,updated_at
   FROM davinci.integrations ORDER BY platform,name,id) t),
 'stores',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT s.id::text,s.marketplace::text,s.status::text,s.integration_id::text,
   s.bling_store_id::text,coalesce(s.apelido_override,c.apelido) AS name,s.updated_at
   FROM davinci.stores s JOIN davinci.companies c ON c.id=s.company_id
   ORDER BY s.marketplace,s.id) t),
 'contas_equipe',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT i.id::text,i.platform::text AS platform,i.account_name AS name,
   i.bling_store_id::text,i.commercial_team::text AS team,(i.archived_at IS NOT NULL) AS archived
   FROM davinci.store_info i WHERE i.commercial_team IS NOT NULL ORDER BY i.id) t),
 'contas_cadastro',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT i.id::text,i.platform::text AS platform,i.account_name AS name,
   i.integration_id::text,i.bling_store_id::text,i.codigo_vinculo::text,
   (i.archived_at IS NOT NULL) AS archived
   FROM davinci.store_info i ORDER BY i.id) t),
 'priorities',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT sku_base AS id,sku_base AS sku,prioridade_estoque::text AS priority
   FROM davinci.produto_regras
   WHERE prioridade_estoque IS NOT NULL AND strpos(sku_base,'+')=0 ORDER BY sku_base) t),
 'pricing',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT p.id::text,p.sku,p.name,
   coalesce(p.department::text,
     CASE WHEN r.slug IN ('celular','mala','eletro') THEN r.slug END) AS department,
   p.model,
   CASE WHEN EXISTS (SELECT 1 FROM davinci.produto_regras_cargas WHERE nome='ean_m529')
     THEN NULL ELSE p.ean END AS ean,
   p.garantia_meses AS warranty_months,NULL::text AS priority,
   p.fotos_url AS photos_url,p.embalagens_url AS packaging_url,
   s.certificado AS certificate,s.numero AS certificate_number,s.modelo AS certificate_model,
   to_char(s.fim,'YYYY-MM-DD') AS certificate_valid_until,
   p.is_active,p.updated_at
   FROM davinci.pricing_products p
   LEFT JOIN davinci.financeiro_suprimentos s ON s.id=p.certificacao_id
   LEFT JOIN davinci.segments f ON f.id=p.segment_id
   LEFT JOIN davinci.segments r ON r.id=coalesce(f.parent_id,f.id)
   ORDER BY p.id) t),
 'certificate_skus',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT k.sku AS id,k.sku,k.suprimento_id::text AS certificate_id,s.certificado AS certificate,
   s.numero AS certificate_number,s.modelo AS certificate_model,
   to_char(s.fim,'YYYY-MM-DD') AS certificate_valid_until
   FROM davinci.financeiro_suprimento_skus k
   JOIN davinci.financeiro_suprimentos s ON s.id=k.suprimento_id
   UNION ALL
   SELECT n.sku,n.sku,NULL,NULL,NULL,NULL,NULL FROM davinci.produto_sem_certificado n
   WHERE NOT EXISTS (SELECT 1 FROM davinci.financeiro_suprimento_skus k2 WHERE k2.sku=n.sku)
   ORDER BY 1) t),
 'product_models',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT r.sku_base AS id,r.sku_base AS sku,c.nome AS model
   FROM davinci.produto_regras r
   JOIN davinci.produto_cadastros c ON c.id=r.produto_modelo_id
   JOIN davinci.produto_cadastro_tipos k ON k.id=c.tipo_id AND k.chave='modelo'
   WHERE btrim(coalesce(c.nome,''))<>'' ORDER BY r.sku_base) t),
 'situations',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT id::text,nome AS name,ativo AS active FROM davinci.situacao_bling ORDER BY id) t),
 'plataformas',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT codigo AS id,codigo,nome,ordem,
   CASE WHEN simbolo_mime IS NULL THEN ''
     ELSE '/api/plataformas/'||codigo||'/simbolo?v='||coalesce(floor(extract(epoch FROM simbolo_em))::bigint,0)::text
   END AS simbolo
   FROM davinci.plataformas ORDER BY ordem,codigo) t),
 'equipes',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT numero::text AS id,nome FROM davinci.equipes ORDER BY numero) t),
 'usuarios',(SELECT coalesce(json_agg(t),'[]') FROM (
   SELECT id::text AS id,open_id,coalesce(email,'') AS email,coalesce(btrim(name),'') AS nome,
     status::text='active' AS ativo FROM davinci.users ORDER BY id) t)
);
ROLLBACK;
