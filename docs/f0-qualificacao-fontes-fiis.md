# F0 — Qualificação de Fontes do Pipeline de FIIs

**Data da verificação:** 2026-12-20
**Referência:** [`docs/SPEC-implementacao-pipeline-fiis.md`](SPEC-implementacao-pipeline-fiis.md) (§9, §11) e [`docs/PRD-pipeline-fiis.md`](PRD-pipeline-fiis.md) (§6.2, §14)  
**Branch da atualização:** `fix/fii-source-config`
**Piloto avaliado (6 FIIs):** `BTLG11`, `HGLG11`, `XPML11`, `KNRI11`, `TRXF11`, `MXRF11`  
**Status:** F0 aprovada para adaptadores gratuitos limitados (`brapi,bolsai`); mapeamento explícito `ticker -> cnpj` adotado; cotas numéricas GCP parcialmente validadas — pendência pontual documentada em §4 e §5.

---

## 1. Resumo executivo e decisões

| Fonte | Papel | Autenticação | Cobertura piloto | Taxa de nulos (campos-chave) | Decisão F0 |
|---|---|---|---|---|---|
| **CVM `inf_mensal_fii_YYYY.zip`** | Regulatório / contábil mensal + cadastro | Nenhuma (público) | 6/6 (1 com defasagem: `TRXF11` até `2026-09`) | 0% nos campos principais (exceções: `Obrigacoes_Aquisicao_Imoveis` vazio em `KNRI11`; `Mandato` vazio em todos) | **`habilitar`** |
| **CVM `registro_fundo_classe.zip`** | Cadastro mestre (RCVM 175) | Nenhuma (público) | Base completa (`2.709` fundos / `1.877` classes FII) | Não cruzado por ticker (sem coluna de ticker) | **`habilitar`** (cadastro complementar; substitui gradualmente `cad_fi.csv`) |
| **CVM `inf_trimestral_fii_YYYY.zip`** | DRE contábil/caixa, indexadores, vencimentos e setor de inquilinos | Nenhuma (público) | Não medido linha a linha em F0 (estrutura validada) | — | **`habilitar`** (opcional em F1/F2 como fonte estruturada complementar) |
| **Fundos.NET (`pesquisarGerenciadorDocumentosDados` + `downloadDocumento`)** | Descoberta e download de Relatórios Gerenciais PDF | Nenhuma (público, sem CAPTCHA observado) | **6/6** com Relatório Gerencial `%PDF-1.7` acessível via `GET` | 0% na descoberta/download via `CNPJ` + `cat=7, tipo=0` | **`habilitar`** (com fallback `official_urls.py` e `GET` direto, **sem `HEAD`**) |
| **BRAPI (`/api/v2/fii/indicators` sem token)** | Preço com data de referência e indicadores de FII | Sem token: `HGLG11` e `MXRF11`; demais indisponíveis | **2/6** sem token | `price` e `asOfDate` disponíveis; preço e NAV da mesma competência | **`habilitar` parcial** para os dois tickers gratuitos; fonte do preço, não do NAV regulatório |
| **Yahoo Finance (`yfinance`)** | Cotação, liquidez, valor de mercado e proventos | Não oficial (sem chave) | **6/6** na amostra anterior | `bookValue`/`priceToBook`: **33%** nulos; `trailingAnnualDividendYield/Rate`: **83%** zerados | **`descartar`** até autorização expressa para coleta automatizada; `yfinance` não concede essa autorização |
| **Bolsaí (`/api/v1/fiis/{ticker}`)** | Preço e indicadores atuais de FIIs | Chave `X-API-Key`; plano grátis documenta 200 req/dia | Cobertura completa documentada; teste real pendente de chave do operador | Payload documenta `reference_date`, `close_price` e `pvp`; histórico diário é Pro | **`habilitar condicionalmente`** com `FII_BOLSAI_API_KEY`; sem liquidez média diária grátis |
| **OkaneBox (`/api/fii/demonstrativos/{ticker}/`)** | Demonstrativos CVM/B3 e proventos | Obrigatória (token licenciado; plano pago) | Não testável sem token | — | **`descartar`** na v1 (HTTP `200` com HTML `"Necessario Token com Licenca"`, redundante com CVM direta gratuita) |

> **Observação sobre P/VP:** `valor_patrimonial_cota` vem da **CVM (`inf_mensal_fii_complemento`)**. O P/VP é derivado do fechamento de mercado e do NAV/CVM da mesma competência, com ambas as fontes registradas em `fontes_por_campo`. Indicadores P/VP de terceiros não substituem esse cálculo.

---

## 2. Detalhamento por fonte

### 2.1 CVM — Informe Mensal Estruturado (`inf_mensal_fii_YYYY.zip`)

- **URL verificada:** `https://dados.cvm.gov.br/dados/FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_2026.zip` (também `2025.zip` disponível com HTTP `200`).
- **Diretório público:** `https://dados.cvm.gov.br/dados/FII/DOC/INF_MENSAL/DADOS/` (HTTP `200`).
- **Formato:** ZIP (`~1,54 MB` para 2026), `content-type: application/zip`, atualizado em `Sat, 19 Dec 2026 18:26:25 GMT`, contendo 3 CSVs (`;`, `latin-1`):
  - `inf_mensal_fii_geral_2026.csv` — 37 colunas (`14.562` linhas em 2026, última competência `2026-11-01`).
  - `inf_mensal_fii_ativo_passivo_2026.csv` — 52 colunas (`Total_Investido`, `Disponibilidades`, `Titulos_Publicos`, `CRI`, `CRI_CRA`, `Obrigacoes_Aquisicao_Imoveis`, `Obrigacoes_Securitizacao_Recebiveis`, `Total_Passivo`, etc.).
  - `inf_mensal_fii_complemento_2026.csv` — 30 colunas (`Valor_Ativo`, `Patrimonio_Liquido`, `Cotas_Emitidas`, `Valor_Patrimonial_Cotas`, `Total_Numero_Cotistas`, `Percentual_Dividend_Yield_Mes`, `Percentual_Rentabilidade_Efetiva_Mes`, etc.).
- **URL de metadados testada:** `.../META/meta_inf_mensal_fii_txt_ativo_passivo.txt` retornou `404` (não depender desse caminho fixo).
- **Autenticação / limites:** nenhuma chave; sem SLA publicado. A CVM informa que pode limitar acessos automatizados excessivos. Rate limit adotado (`0.5 req/s`) + 1 download por execução é adequado.
- **Termos / licença / atribuição:** dados abertos governamentais sob **ODbL** (`dados.cvm.gov.br`), fornecidos *"as is"* sem garantia de continuidade. Citar **CVM / Portal de Dados Abertos (`dados.cvm.gov.br`)** como fonte.
- **Defasagem observada:** competência `2026-11` entregue em `14–15/12/2026` (~15 dias após o fim do mês). Exceção: `TRXF11` (`28.548.288/0001-52`) parou em `2026-09-01` neste arquivo.

#### Amostra real — piloto (CVM `inf_mensal_2026`)

| Ticker | CNPJ verificado | ISIN | Competência | Entrega | Ver | PL (R$) | VP/Cota (R$) | Cotistas | Passivo (R$) | `Segmento_Atuacao` (CVM) |
|---|---|---|---|---|---:|---:|---:|---:|---:|---|
| `BTLG11` | `11.839.593/0001-09` | `BRBTLGCTF000` | `2026-11-01` | `2026-12-15` | 2 | `8.337.919.049,71` | `106,198822` | `552.780` | `580.272.560,57` | `Multicategoria` |
| `HGLG11` | `11.728.688/0001-47` | `BRHGLGCTF004` | `2026-11-01` | `2026-12-15` | 1 | `7.799.558.815,17` | `166,908162` | `631.025` | `1.591.126.131,40` | `Multicategoria` |
| `XPML11` | `28.757.546/0001-00` | `BRXPMLCTF000` | `2026-11-01` | `2026-12-15` | 1 | `7.109.211.779,28` | `104,757900` | `795.552` | `1.018.710.658,87` | `Shoppings` |
| `KNRI11` | `12.005.956/0001-65` | `BRKNRICTF007` | `2026-11-01` | `2026-12-14` | 1 | `4.616.030.992,26` | `163,665555` | `310.174` | `432.971.852,43` | `Multicategoria` |
| `TRXF11` | `28.548.288/0001-52` | `BRTRXFCTF003` | `2026-09-01` | (9 linhas em 2026) | — | `5.993.459.781,25` | `96,001802` | — | `8.719.896.665,26` | `Multicategoria` |
| `MXRF11` | `97.521.225/0001-25` | `BRMXRFCTF008` | `2026-11-01` | `2026-12-15` | 1 | `5.271.703.285,17` | `9,294155` | `1.636.540` | `184.753.304,43` | **`Logística` (inconsistente!)** |

#### Pegadinhas críticas descobertas na CVM (obrigatório tratar em F1)

1. **Schema RCVM 175:** as colunas usam `CNPJ_Fundo_Classe`, `Nome_Fundo_Classe` e `Tipo_Fundo_Classe` (não mais `CNPJ_Fundo`/`Nome_Fundo`). Suportar ambos os nomes no parser com validação explícita.
2. **Sem coluna de ticker:** os CSVs não trazem `Codigo_Negociacao` (apenas `Codigo_ISIN`).
3. **Colisão real de ISIN:** o fundo `63.134.454/0001-75` (`LIQUIDEZ PROJETOS GD FI IMOBILIÁRIO RESP LIMITADA`, 1 cotista, PL R$ 170,7M) aparece em `2026-11-01` com `Codigo_ISIN = BRTRXFCTF003`, colidindo com `TRXF11` (`28.548.288/0001-52`). **Conclusão:** nunca resolver `ticker -> CNPJ` apenas por prefixo de ISIN; usar mapeamento explícito `ticker -> cnpj` (`FII_OFFICIAL_URLS_FILE` / catálogo validado) e sinalizar divergência quando houver múltiplos CNPJs.
4. **Múltiplas versões:** `BTLG11` em `2026-11-01` está em `Versao = 2`; sempre deduplicar pela maior `Versao` para mesma `(CNPJ_Fundo_Classe, Data_Referencia)`.
5. **Anomalias de preenchimento do administrador:**
   - `MXRF11` (papel) está cadastrado com `Segmento_Atuacao = "Logística"` → **não** usar `Segmento_Atuacao` para inferir `tijolo`/`papel`.
   - `XPML11` retornou `Percentual_Dividend_Yield_Mes = -0.008199` (negativo) em `2026-11-01`.
   - `BTLG11` retornou `Percentual_Dividend_Yield_Mes = 0` e `Disponibilidades = 0` em `2026-11-01`.
   - `KNRI11` trouxe `Obrigacoes_Aquisicao_Imoveis = ""` (vazio → `None`, **não** `0`).
   - `Mandato` veio vazio em todos os 6 tickers do piloto.

---

### 2.2 CVM — Cadastro RCVM 175 (`registro_fundo_classe.zip`) e Informe Trimestral (`inf_trimestral_fii_YYYY.zip`)

- **`registro_fundo_classe.zip`:** `https://dados.cvm.gov.br/dados/FI/CAD/DADOS/registro_fundo_classe.zip` — HTTP `200` (`~6,95 MB`, atualizado `2026-12-19 04:30 GMT`).
  - `registro_fundo.csv`: `91.668` linhas (`2.709` FIIs).
  - `registro_classe.csv`: `37.256` linhas (`1.877` classes FII).
  - `registro_subclasse.csv`: `12.274` linhas (`0` FIIs).
  - Substitui progressivamente o legado `cad_fi.csv` (`~17,93 MB`, HTTP `200`), que cobre apenas fundos não adaptados à RCVM 175.
- **`inf_trimestral_fii_YYYY.zip`:** `https://dados.cvm.gov.br/dados/FII/DOC/INF_TRIMESTRAL/DADOS/inf_trimestral_fii_2026.zip` — HTTP `200` (`~2,21 MB`, atualizado `2026-12-19 18:52 GMT`), 16 CSVs.
  - Destaques úteis:
    - `inf_trimestral_fii_complemento_2026.csv`: vencimento de contratos por faixa (até `> 36 meses`), indexadores (`IGPM`, `INPC`, `IPCA`, `INCC`), política de seguro e liquidez.
    - `inf_trimestral_fii_imovel_renda_acabado_inquilino_2026.csv`: `Nome_Imovel`, `Setor_Atuacao`, `Percentual_Receita_Imovel`, `Percentual_Receitas_FII`.
    - `inf_trimestral_fii_resultado_contabil_financeiro_2026.csv`: 95 colunas de resultado contábil × financeiro.
    - `inf_trimestral_fii_imovel_renda_acabado_contrato_2026.csv`: características contratuais.

---

### 2.3 Fundos.NET (B3/CVM) — Relatórios Gerenciais PDF

- **Endpoint público de busca:** `https://fnet.bmfbovespa.com.br/fnet/publico/pesquisarGerenciadorDocumentosDados`
- **Endpoint público de download:** `https://fnet.bmfbovespa.com.br/fnet/publico/downloadDocumento?id={id}`
- **Formato:** busca em `application/json; charset=UTF-8`; download em `application/pdf; charset=UTF-8` (confirmado `%PDF-1.7` em 6/6).
- **Parâmetros verificados (importante!):**
  - `idCategoriaDocumento=6, idTipoDocumento=40` retorna **Informe Mensal Estruturado**, **não** Relatório Gerencial.
  - `idCategoriaDocumento=7, idTipoDocumento=0` retorna **`Relatórios`** (contendo `Relatório Gerencial` e `Outros Relatórios`); `tipo=41` retornou `0` registros.
  - **Regra para F2:** consultar `idCategoriaDocumento=7&idTipoDocumento=0&cnpjFundo={cnpj_14_digitos}&o[0][dataEntrega]=desc` e filtrar `tipoDocumento.strip().lower() == "relatório gerencial"`.
- **Pegadinha de HTTP (`HEAD` vs `GET`):** `HEAD downloadDocumento?id=1407904` retornou HTTP **`520`** (`text/html`), enquanto `GET` (streaming) retornou HTTP **`200`** com `application/pdf` e `%PDF-1.7` em todos os 6 FIIs. **Regra para F2:** não fazer `HEAD` prévio em `downloadDocumento`; usar `GET` em streaming com `max_bytes` e checagem de magic bytes `%PDF-`.
- **Autenticação / CAPTCHA / `robots.txt`:** sem autenticação e sem CAPTCHA observados; `https://fnet.bmfbovespa.com.br/robots.txt` retornou `404`.
- **Termos / limites:** sem API pública oficialmente documentada nem rate limit publicado; WAF/bloqueio por IP pode ocorrer com tráfego agressivo. Manter `FII_RATE_LIMIT_RPS <= 0.5`, `FII_MAX_REPORTS_PER_TICKER = 1`, cache/deduplicação por URL e SHA-256 e fallback `official_urls.py`. Não republicar PDFs.

#### Amostra real — piloto (Fundos.NET)

| Ticker | CNPJ | ID doc | Referência | Entrega | Status | `GET download` | Tamanho (bytes) | Magic |
|---|---|---:|---|---|---|---|---:|---|
| `BTLG11` | `11839593000109` | `1399923` | `30/11/2026` | `02/12/2026 18:28` | `AC` | `200` | `6.276.877` | `%PDF-1.7` |
| `HGLG11` | `11728688000147` | `1407904` | `30/11/2026` | `10/12/2026 21:27` | `AC` | `200` | `2.434.783` | `%PDF-1.7` |
| `XPML11` | `28757546000100` | `1403671` | `30/11/2026` | `07/12/2026 19:03` | `AC` | `200` | `2.782.090` | `%PDF-1.7` |
| `KNRI11` | `12005956000165` | `1399896` | `30/11/2026` | `02/12/2026 18:19` | `AC` | `200` | `957.723` | `%PDF-1.7` |
| `TRXF11` | `28548288000152` | `1402479` | `30/11/2026` | `04/12/2026 18:47` | `AC` | `200` | `5.102.097` | `%PDF-1.7` |
| `MXRF11` | `97521225000125` | `1399950` | `30/10/2026` | `02/12/2026 18:35` | `AC` | `200` | `2.248.628` | `%PDF-1.7` |

*Todos os 6 PDFs ficaram bem abaixo do limite `FII_MAX_PDF_MB = 25` (maior: `6,0 MiB`).*

---

### 2.4 BRAPI (`brapi.dev`)

- **Endpoints testados (sem token):**
  - `GET https://brapi.dev/api/quote/{ticker}?dividends=true&fundamental=true` → **`401` em 6/6** (`BTLG11`, `HGLG11`, `XPML11`, `KNRI11`, `TRXF11`, `MXRF11`).
  - `GET https://brapi.dev/api/v2/fii/indicators?symbols={ticker}` → **`200` em 2/6** (`HGLG11`, `MXRF11`) e **`401` em 4/6**.
  - `GET https://brapi.dev/api/v2/fii/list` → **`401`**.
  - Para `MXRF11` (liberado sem token), `v2/fii/dividends`, `v2/fii/portfolio` e `v2/fii/reports` retornaram **`200`** JSON.
- **Autenticação / limites / planos (documentação pública `brapi.dev`):**
  - Sem token: apenas `HGLG11` e `MXRF11` nos endpoints `/api/v2/fii/*`.
  - Free tier (com token): ~1.000 req/mês, 1 ativo por chamada, 3 meses de histórico, 1 req concorrente; endpoints completos `/api/v2/fii/*` constam no plano **Pro** (pago).
- **Qualidade dos dados (2 tickers liberados):**
  - `navPerShare` **idêntico à CVM** (`HGLG11`: `166.908161810053`; `MXRF11`: `9.294155`).
  - `equity`, `totalAssets`, `sharesOutstanding`, `totalInvestors` idênticos à CVM `2026-11-01`.
  - `segmentType` correto (`HGLG11`: `"tijolo"`, `MXRF11`: `"papel"`), mesmo trazendo `segmentoAtuacao: "Logística"` bruto da CVM para `MXRF11`.
  - `dividendYield12m`: `HGLG11` `9,43%`, `MXRF11` `14,04%`.
- **Confirmação adicional (2026-12-20):** `GET /api/v2/fii/indicators?symbols=HGLG11` respondeu sem token com `price=143.75`, `navPerShare=166.908161810053`, `priceToNav=0.86125207` e `asOfDate=2026-11-01`, compatível com a CVM de `2026-11`.
- **Decisão:** habilitar somente para os dois tickers liberados sem token; não substituir campos regulatórios.

---

### 2.5 Yahoo Finance (`yfinance`)

- **Acesso:** via biblioteca `yfinance` (`>=0.2.50`, já presente em `requirements.txt`), sufixo `.SA`.
- **Cobertura piloto:** **6/6** para `price`, `previousClose`, `marketCap`, `averageVolume`, `averageVolume10days`, `dividendYield` e histórico `dividends` (56–59 eventos; última data `2026-12-01` a `2026-12-17`).
- **Aviso técnico:** `Ticker.fast_info` emite `DeprecationWarning` na versão instalada — preferir `Ticker.info` no adaptador F1.
- **Limites / termos de uso:** **não há API oficial pública** nem SLA/rate limit documentado. Os termos do Yahoo vedam coleta por meios automatizados sem permissão expressa prévia; `yfinance` não é autorização e sofre throttling (`429`) ou quebras de schema sem aviso. **Decisão:** não usar no pipeline até haver autorização expressa/licença documentada.

#### Amostra real e divergências — Yahoo Finance × CVM / BRAPI

| Ticker | Preço (YF) | MarketCap (YF) | AvgVol (YF) | `bookValue` (YF) | VP/Cota (CVM) | Div. VP (%) | `priceToBook` (YF) | `dividendYield` (YF) | `dy_12m` calc. YF divs | `trailingAnnualDividendYield` (YF) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `BTLG11` | `94,50` | `6.557.321.728` | `244.145` | `106,229` | `106,199` | `+0,03%` | `0,8896` | `10,31%` | `10,24%` | `0,0%` *(inválido)* |
| `HGLG11` | `143,75` | `6.095.651.840` | `125.421` | `158,239` | `166,908` | **`-5,19%`** | `0,9084` *(BRAPI: `0,8613`, +5,48%)* | `9,89%` | `9,43%` *(BRAPI: `9,43%`)* | `0,0%` *(inválido)* |
| `XPML11` | `84,90` | `5.459.753.984` | `261.560` | **`None`** | `104,758` | *nulo* | **`None`** | `11,43%` | `12,76%` | `0,0%` *(inválido)* |
| `KNRI11` | `146,10` | `4.120.611.584` | `48.833` | `160,185` | `163,666` | **`-2,13%`** | `0,9121` | `9,07%` | `9,18%` | `0,0%` *(inválido)* |
| `TRXF11` | `47,00` | `1.527.184.384` | `638.990` | **`None`** | `96,002` *(2026-09)* | *nulo* | **`None`** | `23,49%` | `25,11%` | `0,0%` *(inválido)* |
| `MXRF11` | `8,44` | `3.887.696.896` | `2.558.950` | `9,926` | `9,294` | **`+6,80%`** | `0,8503` *(BRAPI: `0,9081`, -6,37%)* | `13,72%` | `14,03%` *(BRAPI: `14,04%`)* | `16,61%` *(divergente)* |

- **Principais achados:**
  - `preco` idêntico ao da BRAPI nos 2 tickers comparáveis (`HGLG11`: `143,75`; `MXRF11`: `8,44`).
  - `dy_12m` calculado somando `dividends` (365d) ÷ preço bateu em `0,01 p.p.` com a BRAPI (`9,43%` e `14,03%` vs `14,04%`). Atenção: datas de `dividends` no Yahoo são **datas ex**, não pagamento.
  - `info.dividendYield` diverge de `+0,46 p.p.` (`HGLG11`) a `-0,32 p.p.` (`MXRF11`).
  - `bookValue` / `priceToBook` tem **33% de nulos** e divergência de até **6,80%** contra CVM.
  - `trailingAnnualDividendYield` / `Rate` retorna **`0.0` falso** em 5/6 tickers → **nunca** coletar esse campo (viola invariante *ausência ≠ zero*).
- **Decisão:** dados Yahoo não serão usados pelo pipeline enquanto não houver autorização expressa para coleta automatizada.

---

### 2.6 Bolsaí (`usebolsai.com`)

- **Endpoints testados:**
  - `GET https://usebolsai.com/health` → `200` `{"status":"ok",...}`
  - `GET https://api.usebolsai.com/health` → `200` `{"status":"ok",...}`
  - `GET https://api.usebolsai.com/v1/fiis/MXRF11` → `404` HTML.
  - `GET https://usebolsai.com/api/v1/fiis/MXRF11` → `401` JSON `{"error":"API key required","detail":"Include X-API-Key header or api_key query parameter","docs":"/docs"}`.
- **Autenticação / limites / termos:** requer conta (login Google) e chave `X-API-Key`. Free tier documentado: **200 req/dia** (reset 00:00 UTC, `429` acima do limite, até 5 chaves/conta). Proíbe múltiplas contas para contornar cota.
- **Documentação atual (2026-12-20):** plano gratuito permite fundamentos e preços atuais; `GET /api/v1/fiis/{ticker}` documenta `reference_date`, `close_price` e `pvp`. A rota `/history` e histórico de preços estão marcados como Pro. A chave não foi fornecida para teste real.
- **Decisão:** habilitar como fallback para preço atual com chave gratuita do operador; não usar para `liquidez_diaria_media`, pois o histórico diário é Pro.

---

### 2.7 OkaneBox (`okanebox.com.br`)

- **Endpoints testados:**
  - `GET https://www.okanebox.com.br/api/fii/demonstrativos/MXRF11/` → **`200`** `text/html; charset=utf-8` com corpo `"Necessario Token com Licenca"`.
  - `GET https://www.okanebox.com.br/api/acoes/proventos/MXRF11/` → **`200`** `text/html; charset=utf-8` com corpo `"Necessario Token de Acesso - Veja os planos em okanebox.com.br"`.
- **Autenticação / limites / termos:** exige token pago/licenciado (plano API Premium ~R$ 599,92/ano à vista ou ~R$ 62,05/mês segundo site público); dados gratuitos têm delay (~30 dias) e janela restrita. Retornar HTTP `200` com texto plano de erro exige cuidado extra contra falso sucesso.
- **Decisão:** **`descartar`** na v1 (redundante com CVM pública gratuita e exige licença paga).

---

## 3. Matriz consolidada de campos × fonte recomendada

| Campo canônico | Fonte primária | Fallback | Nunca usar |
|---|---|---|---|
| Cadastro (`cnpj`, `nome`, `administrador`, `situacao`, `isin`) | CVM `inf_mensal_geral` + `registro_fundo_classe` | `data/ativos_b3.json` (seed local) | — |
| `categoria` (`tijolo`/`papel`/`hibrido`) | Config oficial / override manual / relatório gerencial | `desconhecido` | `Segmento_Atuacao` da CVM (ex.: `MXRF11 = "Logística"`) ou regex no ticker |
| `patrimonio_liquido`, `ativo_total`, `passivo_total`, `obrigacoes_cri`, `caixa_tvm`, `qtd_cotas`, `valor_patrimonial_cota` | CVM `inf_mensal` (`ativo_passivo` + `complemento`) | Relatório Gerencial PDF | Yahoo `bookValue` |
| `preco` | BRAPI mensal para HGLG11/MXRF11; Bolsai atual com chave | — | Yahoo sem autorização |
| `valor_mercado` | Não coberto pelos adaptadores gratuitos implementados | Fonte licenciada após qualificação | Inferir de cotação pontual |
| `liquidez_diaria_media` | Nenhum provedor gratuito qualificado com histórico diário | Plano pago com histórico | Inferir de cotação pontual |
| `p_vp` | Derivado (`preco` ÷ `valor_patrimonial_cota` CVM), somente competência coincidente | — | Yahoo `priceToBook` ou razão de competência divergente |
| `dy_12m` | Derivado de eventos oficiais / `dy_12m` com metodologia | Yahoo `dividends` (data ex, 365d) ÷ `preco` | Yahoo `trailingAnnualDividendYield` |
| Vacância, imóveis, inquilinos, % atípica, WALE, carteira CRI, high grade/yield, resultado caixa, reserva, guidance | Relatório Gerencial PDF (Fundos.NET `cat=7`) | `official_urls.py` + CVM `inf_trimestral` (indexadores/vencimentos/setor) | Inferência automática |

---

## 4. Resolução das decisões pendentes (§11 da SPEC)

1. **URLs/formato CVM e Fundos.NET:** confirmados e documentados acima; atenção a:
   - Schema RCVM 175 (`CNPJ_Fundo_Classe`, `Nome_Fundo_Classe`);
   - Mapeamento explícito `ticker -> cnpj` (colisão de ISIN em `TRXF11`);
   - `GET` em streaming (nunca `HEAD`) no `downloadDocumento` do Fundos.NET;
   - Filtro `idCategoriaDocumento=7&idTipoDocumento=0` + `tipoDocumento == "Relatório Gerencial"`.
2. **Provedores gratuitos de mercado (decisão atualizada em 2026-12-20):** habilitar `brapi,bolsai` por padrão. BRAPI sem token cobre somente HGLG11 e MXRF11. Bolsai oferece preço/indicadores atuais no plano grátis mediante chave e limite documentado de 200 chamadas/dia; configurar por `FII_BOLSAI_API_KEY`. Nenhuma das rotas gratuitas qualificadas fornece histórico diário de volume, portanto liquidez média segue `N/D`. Yahoo fica fora até autorização expressa para coleta automatizada.
3. **Janela inicial (`FII_HISTORY_MONTHS`, `FII_MAX_REPORTS_PER_TICKER`):** manter defaults propostos na SPEC (`FII_HISTORY_MONTHS=12`, `FII_MAX_REPORTS_PER_TICKER=1`), pois `inf_mensal_fii_2026.zip` tem apenas `1,54 MB` e os 6 relatórios mais recentes somam `~19,8 MB` (`0,9–6,3 MB` cada).
4. **Ambiente GCP alvo (`analise-de-ativos-515317`, `us-central1`) — parcialmente validado via CLI:**
   - APIs ativas confirmadas: `run.googleapis.com` e `firestore.googleapis.com`.
   - Cloud Run Jobs existentes: nenhum (`Listed 0 items.`).
   - Serviço `analise-de-ativos` ativo em `us-central1`: `minScale: '0'`, `cpu-throttling: 'true'`, `startup-cpu-boost: 'true'`, `1000m` CPU (1 vCPU) e `512Mi` RAM. **Confirma D12:** em produção é obrigatório `FII_RUNNER_BACKEND=cloud_run_job` (não depender de `thread` em background com CPU throttled e scale-to-zero).
   - **Pendência pontual:** valores numéricos de cota (especialmente leitura/escrita do Firestore e concorrência de Cloud Run Jobs) não puderam ser lidos via `gcloud beta quotas` devido a `SERVICE_DISABLED` no quota project do ADC (`618104708054`). Confirmar em *IAM e administrador → Cotas e limites do sistema* no Console GCP (ou leitura REST com token da conta ativa sem depender do ADC) antes de escalar além do piloto.
5. **Alinhamento pós-sync com `origin/main` (`2733b65`):** a repo já contém `app/repositories/fii_snapshot_repository.py`, `app/services/fii_data_provider.py`, `app/services/fii_analysis_service.py`, `docs/SPEC-analise-triagem-fiis.md` e `data/fiis_analysis_snapshot.json` (12 itens; sem `TRXF11` e `MXRF11`). Em F1/F4, garantir compatibilidade sem regressão com esses módulos existentes.
   - *Nota de preservação:* o `docs/tarefa.md` original do pipeline de FIIs foi preservado em [`docs/tarefa-pipeline-fiis.md`](tarefa-pipeline-fiis.md) para não sobrescrever `origin/main:docs/tarefa.md` (auditoria de layout).

### Mapeamento explícito `ticker -> cnpj` aprovado para o piloto

```json
{
  "BTLG11": "11839593000109",
  "HGLG11": "11728688000147",
  "XPML11": "28757546000100",
  "KNRI11": "12005956000165",
  "TRXF11": "28548288000152",
  "MXRF11": "97521225000125"
}
```

---

## 5. Gate F0 — Checklist para liberação de F1

- [x] URLs públicas CVM verificadas (`inf_mensal`, `inf_trimestral`, `registro_fundo_classe`, `cad_fi`).
- [x] Endpoint público Fundos.NET verificado para descoberta (`cat=7, tipo=0`) e download (`GET`, `%PDF-1.7`) em 6/6 FIIs.
- [x] Provedores candidatos testados (`BRAPI`, `Yahoo Finance`, `Bolsaí`, `OkaneBox`) com termos, auth, limites e divergências registrados.
- [x] Decisão explícita (`habilitar` / `fallback` / `descartar`) registrada por fonte.
- [x] Nenhuma variável `FII_MARKET_PROVIDERS`, `FII_CVM_*_URL` ou `FII_FUNDOSNET_URL` fixada em código/produção.
- [x] Branch sincronizada com `origin/main` (`2733b65`).
- [x] Limites, autenticação e campos dos planos gratuitos BRAPI/Bolsai documentados; Yahoo excluído sem autorização expressa.
- [x] Mapeamento explícito `ticker -> cnpj` do piloto aprovado.
- [~] Ambiente GCP `analise-de-ativos-515317` (`us-central1`) **parcialmente validado via CLI**: APIs `run.googleapis.com` e `firestore.googleapis.com` ativas, 0 Cloud Run Jobs existentes, baseline do serviço `analise-de-ativos` confirmado (`minScale: 0`, `cpu-throttling: true`, `1000m`, `512Mi`).
- [ ] **Pendência pontual:** confirmar valores numéricos de cota (leitura/escrita Firestore e concorrência de Cloud Run Jobs) no Console GCP ou via REST sem depender do quota project `618104708054`.
