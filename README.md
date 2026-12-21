# Análise Ativos

Screener fundamentalista de empresas, bancos e FIIs da B3, com score proprietário, filtros de qualidade, valuation por dividendos (preço teto Bazin e margem de segurança), cash-yield e calculadora secundária de preço justo.

## Execução

Requer Python 3.12 ou superior. No terminal Bash:

```bash
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Acesse `http://127.0.0.1:8000/empresas` (screener principal), `http://127.0.0.1:8000/fiis` (triagem de fundos imobiliários) e `http://127.0.0.1:8000/calculadora` para a calculadora secundária de valuation Bazin. Consulte a documentação da API em `http://127.0.0.1:8000/docs`.

Páginas disponíveis (menu principal: **Empresas**, **Bancos**, **FIIs**, **Notícias**, **Metodologia**):
- `/empresas`: Screening fundamentalista universal de empresas da B3 ("Empresas de Qualidade") com score, filtros, colunas opcionais de valuation (preço teto Bazin, cash-yield e margem de segurança), modal de detalhes e exportação.
- `/bancos`: Screening fundamentalista de bancos da B3 (ROE, P/VP, CAGR de lucros, Dividend Yield e LPA).
- `/fiis`: Alias de compatibilidade que redireciona para `/fiis/triagem`.
- `/fiis/triagem`: Triagem de risco sobre `fii_snapshots` (alavancagem bruta e líquida, cobertura de caixa, reserva acumulada e concentração de receita), com semáforo `verde`/`amarelo`/`vermelho`, chips de filtro rápido (*P/VP < 1*, *Cobertura ≥ 100%*, *Com alerta de risco*) e modal de histórico por competência. Campos ausentes ficam explícitos como `N/D` (nunca zero).
- `/noticias` (e `/`): Portal de notícias financeiras e de tecnologia com filtros por categoria via feeds RSS (`listaRss.txt`).
- `/metodologia`: Critérios de avaliação, fórmulas, fontes de dados e limitações. `/como-funciona` é mantido como alias histórico.
- `/calculadora`: Ferramenta secundária de valuation pelo Método de Bazin com gráficos e histórico.
- `/cash-yield`: Seleção das 30 melhores ações pelo critério de cash-yield com modal de análise (ferramenta secundária, acessível a partir de Empresas).
- `/gerarlista`: Área de operações protegida por usuário e senha. No primeiro acesso, crie a conta única; depois, entre com as credenciais. A senha é armazenada como hash no Firestore e a sessão usa cookie `HttpOnly` com expiração de 12 horas. Após entrar, é possível iniciar varreduras de cash-yield e atualizar a base de FIIs, com progresso e recuperação após reload. A conta única é temporária para o MVP; não há recuperação de senha nem papéis administrativos.
- `/ranking`: Ranking de ativos (desativado por padrão; requer `ENABLE_RANKING=true`).

## Funcionalidades

- O Dividend Yield é recalculado com os dividendos do último ano civil completo divididos pelo preço atual, independentemente do período escolhido para o preço justo. Divergências em relação à fonte e distribuições anuais atípicas são sinalizadas.
- Na interface, o preço justo usa os últimos 3 ou 5 anos civis encerrados (padrão: 3) ou todos os anos retornados até a consulta. A API também aceita os pagamentos dos últimos 12 meses (LTM). Os períodos de 3 e 5 anos contabilizam anos sem registros como zero e os sinalizam; todo o histórico inclui apenas anos retornados, inclusive o ano atual parcial, sem pagamentos futuros. Ano encerrado não garante que a fonte contenha todos os registros.
- O LTM soma pagamentos com data entre a data equivalente do ano anterior (exclusiva) e a data da consulta (inclusiva). Registros sem data de pagamento válida ou com apenas prazo são omitidos, com aviso de que o total pode estar incompleto. Se não houver datas de pagamento, o indicador fica indisponível e a análise LTM é recusada. O Yahoo Finance fornece datas ex-dividendo, não datas de pagamento; seus anos são agregados por data ex e não permitem LTM pago. Quando a BRAPI não informa a data de pagamento de um registro, seu ano pode ser baseado na data ex ou data-com, com aviso.
- O campo de taxa é editável; 6%, 8% e 10% são sugestões, não recomendações. A classificação considera 10% e -10% como Justa, 30% como Barata e -30% como Cara.
- O resumo mostra mínimo, máximo e média anual dos valores utilizados. O crescimento médio é a média aritmética das variações percentuais anuais consecutivas; fica indisponível em caso de lacunas, anos sem registro ou base zero. No LTM, estatísticas de anos civis não se aplicam. Os cenários de 6%, 8% e 10% usam os mesmos dividendos selecionados.
- A contagem de eventos representa registros válidos retornados pela fonte, inclusive eventuais pagamentos futuros, e pode diferir da quantidade usada no cálculo.
- A análise apresenta a fonte e a data da consulta, os dividendos anuais usados, a memória completa do cálculo e gráficos de preço e dividendos.
- Valores financeiros e percentuais são exibidos com duas casas decimais; os cálculos usam a precisão original, portanto os resultados podem diferir de operações feitas com os valores arredondados mostrados na tela.
- Quando ativado, o ranking consulta BBAS3, BBSE3, ITSA4, PETR4, TAEE11, CMIG4, TRPL4 e SAPR4. Alterar a ordenação reutiliza os dados carregados, sem novas consultas; use "Atualizar ranking" para consultar novamente. A comparação aceita até quatro ativos.
- Ao consultar um ticker com pares setoriais cadastrados, a comparação é preenchida e executada automaticamente. Os grupos de pares são uma lista curada em `app/services/sector_peer_service.py`; quando um provedor não retorna dados para um par, os demais ativos disponíveis continuam sendo exibidos. A comparação automática continua gerando consultas, mesmo com o ranking desativado.
- Clique no ticker de uma coluna da comparação para calcular e carregar sua análise, mantendo a taxa e o período selecionados. Quando o ranking estiver ativado, atualize-o após alterar esses parâmetros.
- O campo de ativo pesquisa localmente por ticker, símbolo Yahoo ou nome, inclusive sem acentos, e apresenta até 10 sugestões selecionáveis por mouse ou teclado. O catálogo `data/ativos_b3.json` é carregado uma vez por página; trata-se de um snapshot sem atualização automática ou garantia de cobertura completa. A consulta do ativo selecionado ainda depende das fontes de mercado.
- A página `/cash-yield` lista as 30 melhores ações para compra pelo critério de cash-yield: y1 = dividendos do ano ÷ preço atual × 100 igual ou superior a 6 em cada um dos três últimos anos civis encerrados, com dividendos pagos em todos eles. A tabela exibe preço atual, preço-teto Bazin (DPA médio de 3 anos ÷ `BAZIN_RATE`), y1 do último ano e y1 mínimo, com ordenação padrão por y1 mínimo decrescente. O clique no ticker abre a página correspondente no Investidor10, e o botão **Análise** abre um modal interativo com o veredito completo, múltiplos de saúde financeira adaptados por setor e riscos. A página `/gerarlista` inicia ou atualiza a varredura em segundo plano (pode levar vários minutos) no catálogo completo ou, pelo botão **Gerar piloto**, apenas nos 4 ativos de validação (`ITUB4, BBAS3, WEGE3, VALE3`, configuráveis por `MARKET_TICKERS`); a varredura do piloto substitui temporariamente a lista exibida e inclui um aviso no resultado. O resultado é salvo em `data/cash_yield_cache.json` (configurável por `CASH_YIELD_CACHE_PATH`; `CASH_YIELD_WORKERS` define as consultas simultâneas, padrão 4). O universo são as ações e units de `data/ativos_b3.json`. Os dados de cada ativo ficam salvos no SQLite da aplicação (`DATABASE_PATH`): os dividendos são reutilizados por 30 dias (ou até a virada do ano) e o preço por 1 dia; só o que estiver vencido é consultado novamente, e ativos não encontrados são lembrados por 1 dia. Em ambientes com disco temporário (como o Cloud Run), defina `STORAGE_BACKEND=firestore` para guardar os dados dos ativos, a lista pronta e o progresso da varredura no Firestore, que persistem entre deploys e instâncias (opcionais: `FIRESTORE_PROJECT` e `FIRESTORE_PREFIX`; passo a passo em `docs/configuracao-firestore.md`). É preciso ativar o Firestore no projeto Google (modo Native) e conceder à conta de serviço do Cloud Run o papel "Cloud Datastore User". Sem essa variável, o padrão continua sendo o SQLite local. O y1 histórico usa o preço atual, pois as fontes não informam o preço da época de cada pagamento, e tarifas reguladas, notícias, empresas do mesmo grupo e a conversão em dólar exigem verificação manual. Após o y1, a varredura consulta indicadores de balanço no Yahoo Finance (salvos no cache) e exclui ações com dívida líquida/EBITDA acima de 3, EBITDA ≤ 0 com dívida, caixa operacional negativo, ROE negativo ou volume médio abaixo de R$ 1 milhão/dia; dívida/EBITDA acima de 2, volume abaixo de R$ 5 milhões, FCF negativo, liquidez corrente abaixo de 1 ou dados ausentes geram "atenção". A lista ordena primeiro as aprovadas. Os limites estão em `app/services/bazin_analysis.py`.
- A página inicial `/` (alias de `/noticias`) exibe notícias por categoria (Política, Economia, Mercado Financeiro, Internacional, Criptomoedas, Tecnologia e IA), com filtros e leitura via feeds RSS configurados em `listaRss.txt`. O screener fundamentalista fica em `/empresas`; a calculadora de valuation e comparação de múltiplos em `/calculadora`.
- A página `/metodologia` (alias `/como-funciona`) explica os critérios de avaliação (score, ROE, P/VP, DY, CAGR, liquidez, endividamento), as fórmulas (ROE, P/VP, DY, CAGR, preço teto Bazin e margem de segurança), as fontes de dados (Yahoo Finance, demonstrações financeiras públicas, RSS e catálogo local) e as limitações da ferramenta.
- A página `/bancos` executa screening fundamentalista de bancos e holdings bancárias da B3 (universo definido por descoberta automática no catálogo local + classificação setorial + overrides em `data/bancos_universo.json`, sem seguradoras ou classes duplicadas). Cada banco é avaliado com score de 0 a 100 ponderado por **ROE (30%)**, **P/VP (30%)**, **CAGR de lucros (20%)**, **Dividend Yield (10%)** e **LPA yield (10%)** (com LPA absoluto usado como primeiro desempate). Bancos aprovados atendem simultaneamente a `ROE >= 15%`, `P/VP <= 1,5`, `CAGR >= 5%`, `DY >= 3%` e `Score >= 70,0`. O CAGR usa até 5 anos fiscais consecutivos do Yahoo Finance (mínimo de 4 observações anuais) e exibe a janela real calculada; o DY prioriza pagamentos LTM quando datados na fonte e recorre ao último ano civil encerrado quando indisponível. Indicadores ausentes nunca são estimados. O ROE é calculado pela aplicação como lucro líquido dos últimos 12 meses atribuível aos acionistas dividido pelo patrimônio líquido total consolidado do balanço mais recente, com fallback anual sinalizado na origem. O snapshot é persistido em `BANK_SCREENING_CACHE_PATH` (`data/bank_screening_cache.json`) ou no Firestore (`STORAGE_BACKEND=firestore`, coleção `bank_screening`). Variáveis configuráveis: `BANK_SCREENING_CACHE_PATH`, `BANK_SCREENING_UNIVERSE_PATH`, `BANK_SCREENING_WORKERS`, `BANK_SCREENING_PILOT_TICKERS` e `BANK_STATEMENTS_TIMEOUT`. Esta tela tem finalidade exclusivamente educacional e não constitui recomendação de compra ou venda.
- A página `/empresas` ("Empresas de Qualidade") executa screening fundamentalista universal das empresas da B3 (`STOCK` e `UNIT` de `data/ativos_b3.json`, sem frações, ETFs, FIIs, BDRs ou fundos, com uma única classe por empresa e overrides opcionais em `data/empresas_universo.json`). Cada empresa é avaliada por **ROE (25%)**, **ROIC (25%)**, **CAGR de lucros (20%)**, **Margem Líquida (10%)**, **Dívida Líquida/EBITDA (10%)**, **P/L (5%)** e **P/VP (5%)**, com score normalizado de 0 a 100. Empresas elegíveis atendem a `ROE >= 15%`, `ROIC >= 10%`, `CAGR >= 10%`, `Margem Líquida >= 10%`, `Dívida Líquida/EBITDA <= 3` e `0 < P/L <= 15`; aprovação ("Empresa de Qualidade") exige elegibilidade e `Score >= 70,0`. Empresas com `ROE <= 0`, `ROIC <= 0`, `Lucro Líquido <= 0` ou `P/L <= 0` são excluídas do ranking padrão (visíveis apenas com `incluir_reprovadas=true`). O CAGR usa até 5 anos fiscais consecutivos (mínimo de 4 observações anuais) e pode ter janela menor que 5 anos; o DY prioriza LTM quando há datas de pagamento válidas na fonte e usa o último ano civil encerrado caso contrário; o ROE é calculado pela aplicação como lucro líquido dos últimos 12 meses atribuível aos acionistas dividido pelo patrimônio líquido total consolidado do balanço mais recente, com fallback anual sinalizado na origem; o setor financeiro tem ROIC e Dívida Líquida/EBITDA marcados como não aplicáveis (não entra no ranking universal e segue em `/bancos`). O snapshot fica em `COMPANY_SCREENING_CACHE_PATH` (ou coleção `empresas_screening` no Firestore) e o cache de métricas por ativo em `COMPANY_SCREENING_METRICS_PATH` (ou `empresas_screening_metricas`). Variáveis: `COMPANY_SCREENING_CACHE_PATH`, `COMPANY_SCREENING_UNIVERSE_PATH`, `COMPANY_SCREENING_METRICS_PATH`, `COMPANY_SCREENING_WORKERS`, `COMPANY_SCREENING_PILOT_TICKERS`, `COMPANY_STATEMENTS_TIMEOUT` e `COMPANY_SCREENING_METRICS_TTL_HOURS`. Esta tela tem finalidade exclusivamente educacional e não constitui recomendação de compra ou venda.
- A página `/fiis/triagem` exibe a triagem operacional de risco dos snapshots de FIIs persistidos no pipeline; a rota `/fiis` redireciona para ela. Campos ausentes permanecem explícitos como `N/D`; consulte relatórios oficiais antes de decisões.
- A interface usa tema escuro por padrão, respeita a preferência salva e oferece carregamento visual e layout responsivo.

## API

- `GET /api/v1/assets` retorna o catálogo local de ativos (`data/ativos_b3.json`) usado para autocomplete e varredura.
- `POST /api/v1/auth/setup`, `POST /api/v1/auth/login` e `POST /api/v1/auth/logout` gerenciam a conta única da área `/gerarlista`; o cadastro é aceito apenas enquanto não houver conta, e as operações protegidas usam cookie de sessão e CSRF.
- `GET /api/v1/valuation/{ticker}?taxa=0.06&periodo=5anos` calcula um ativo.
- `GET /api/v1/ranking?ordem=potencial` consulta o ranking quando habilitado; caso contrário, retorna HTTP 503 sem consultar as fontes. `ordem` aceita `potencial`, `dy` ou `classificacao`.
- `GET /api/v1/cash-yield/{ticker}/analise?taxa=0.06` retorna a análise detalhada Bazin (veredito; preço-teto principal pela média do DPA dos 3 últimos anos fechados, comparação com o LTM e preço-teto conservador; saúde financeira adaptada ao setor — bancos e holdings não são avaliados por dívida/EBITDA — e riscos, incluindo ponto do ciclo, classes ON/PN e payout). Indicadores ausentes são informados como indisponíveis, nunca estimados.
- `GET /api/v1/news?categorias=Economia&categorias=Tecnologia%20e%20IA` retorna notícias por categoria, lidas das fontes RSS configuradas em `listaRss.txt`.
- `GET /api/v1/cash-yield` retorna o último resultado da seleção por cash-yield (`status`: `vazio`, `calculando` ou `pronto`); cada item inclui `preco_atual` e `preco_teto` (média dos dividendos dos três anos fechados dividida pela taxa `BAZIN_RATE`). `POST /api/v1/cash-yield/refresh` inicia uma nova varredura e responde HTTP 202; exige sessão da área `/gerarlista` e CSRF.
- `GET /api/v1/bancos/screening` retorna o snapshot do screening bancário com filtros opcionais (`roe_min`, `p_vp_max`, `dy_min`, `cagr_min`, `score_min`, `somente_aprovados`) e destaques. `POST /api/v1/bancos/screening/refresh?escopo=universo|piloto` inicia a varredura em segundo plano e responde HTTP 202.
- `GET /api/v1/empresas/screening` retorna o snapshot do screening fundamentalista universal com filtros (`setor`, `segmento`, `score_min`, `roe_min`, `roic_min`, `pl_max`, `p_vp_max`, `margem_liquida_min`, `divida_liquida_ebitda_max`, `dy_min`, `cagr_min`, `cash_yield_min`, `somente_aprovadas`, `incluir_reprovadas`, `ordenar_por`, `direcao`), resumo e facetas. Cada item inclui `preco_teto_bazin`, `margem_seguranca`, `cash_yield` e `status_valuation` (`barata`, `justa`, `cara` ou `indisponivel`), derivados do dividend yield e da taxa Bazin configurada. `POST /api/v1/empresas/screening/refresh?escopo=universo|piloto&forcar=true|false` inicia a atualização em segundo plano (HTTP 202). `GET /api/v1/empresas/screening/export?formato=csv|xlsx|pdf` exporta o conjunto filtrado e ordenado.
- APIs legadas de análise de FIIs: `GET /api/v1/fiis/analysis`, `POST /api/v1/fiis/analysis/refresh`, `GET /api/v1/fiis/presets` e `PUT /api/v1/fiis/preferences` permanecem disponíveis por compatibilidade, mas não são usadas pela interface atual. A tela ativa é `/fiis/triagem`, baseada nos snapshots do pipeline.
- Pipeline de FIIs (aditivo): `POST /api/v1/fiis/refresh` inicia atualização manual assíncrona (`202`; `modo=incremental|completa`, `escopo=piloto|universo`) autenticando pela sessão de `/gerarlista`; `FII_OPERATOR_TOKEN` permanece opcional apenas para compatibilidade com clientes antigos. O piloto usa CNPJs validados e, sem URLs explícitas, consulta o arquivo anual corrente da CVM e a busca pública de relatórios gerenciais Fundos.NET. Execução ativa responde `409`. `GET /api/v1/fiis/execucoes/atual` e `GET /api/v1/fiis/execucoes/{run_id}` expõem progresso/contadores sem segredos; `GET /api/v1/fiis` lista cadastros (`categoria`, `situacao`, `limite`), `GET /api/v1/fiis/{ticker}` retorna cadastro + último snapshot + avisos, `GET /api/v1/fiis/{ticker}/indicadores` filtra a série mensal (`competencia_inicio`, `competencia_fim`, `fonte`) e `GET /api/v1/fiis/{ticker}/relatorios` lista relatórios/evidências sanitizados. Todos os GETs consultam somente o Firestore e respondem `503` sanitizado quando a base está indisponível.
- Triagem de FIIs (aditivo): `GET /api/v1/fiis/triagem` lista o snapshot mais recente de cada FII com derivados (`passivo_sobre_ativo_pct`, `alavancagem_liquida_pl_pct`, `cobertura_caixa_pct`, `reserva_sobre_rendimento`, `flag_concentracao`), semáforos (`status_alavancagem`, `status_cobertura`, `status_reserva`, `status_geral`), `tem_alerta`, `campos_ausentes` e `avisos`; aceita `status_alavancagem`, `status_cobertura`, `p_vp_max` e `apenas_com_alerta`. `GET /api/v1/fiis/{ticker}/historico?limite=24` retorna a série de snapshots em ordem decrescente de competência. `POST /api/v1/fiis/snapshots` cria/atualiza um snapshot mensal (merge) exigindo a sessão da área de operações (ou o token antigo enquanto a compatibilidade estiver ativa); ausência de operando permanece `None` e nunca vira zero.
- `GET /api/v1/comparison?tickers=ITSA4&tickers=BBAS3` compara de um a quatro ativos.
- `GET /api/v1/market/{ticker}?inicio=2024-01-01&fim=2024-12-31` lê o histórico de cotações e proventos persistido pelo pipeline de mercado. Aceita `incluir_cotacoes=false` e `incluir_proventos=false`; sem `fim`, usa a data corrente na B3; sem `inicio`, usa `MARKET_YEARS` anos. Responde 400 para ticker/data inválidos ou intervalo acima de `MARKET_MAX_RANGE_DAYS` e 503 quando o Firestore ou o ADC estão indisponíveis.

As taxas da API são decimais: `0.06` representa 6%. Na interface, a taxa é informada em porcentagem.
Os três endpoints aceitam `periodo=ltm`, `3anos`, `5anos` ou `todos` (padrão: `5anos`).

A BRAPI pode exigir autenticação e um plano que inclua os dados de proventos. Configure a chave na variável de ambiente `BRAPI_API_KEY` antes de iniciar o servidor; não a inclua no código ou no Git. Sem acesso à BRAPI, o fallback Yahoo Finance continua disponível, mas não permite calcular pagamentos LTM.

Para investigar falhas, consulte os logs do serviço: as mensagens da aplicação informam o ticker e, quando disponível, o status HTTP da BRAPI ou o tipo da exceção. Elas não incluem a chave, URLs de requisição nem o conteúdo das respostas. Status 401, 403 e 429 podem indicar, respectivamente, problema de autenticação, restrição do plano ou limite de requisições; consulte também a documentação da fonte. Mensagens emitidas por bibliotecas externas podem ter outro formato.

## Pipeline de mercado

O pacote `src/` ingere cotações e proventos da B3 no Firestore e é executado como
Cloud Run Job, separado da aplicação web:

```bash
python -m src.cli --full --dry-run
python -m src.cli --full
python -m src.cli --incremental
```

- Modos `--full` (janela de `MARKET_YEARS` anos) e `--incremental` (últimos
  `MARKET_INCREMENTAL_DAYS` dias). `--dry-run` não cria cliente Firestore e não
  exige ADC.
- Universo: `--catalog`/`MARKET_TICKERS_FROM_CATALOG=true` (376 ações e units),
  `--tickers-file` (`.json` ou `.txt`) ou `--tickers`/`MARKET_TICKERS` (piloto:
  `ITUB4,BBAS3,WEGE3,VALE3`).
- Escritas idempotentes com `merge=True` e ID determinístico de provento
  (`ticker_tipo_data_com_valor`); o incremental une os pregões por data e não
  apaga dias antigos.
- Autenticação apenas por ADC. Variáveis: `GOOGLE_CLOUD_PROJECT`,
  `FIRESTORE_PROJECT`, `FIRESTORE_DATABASE`, `MARKET_FIRESTORE_PREFIX`,
  `MARKET_YEARS`, `MARKET_INCREMENTAL_DAYS`, `MARKET_MAX_RANGE_DAYS`,
  `MARKET_WORKERS`, `MARKET_BATCH_SIZE`, `MARKET_MAX_RETRIES`,
  `MARKET_RETRY_BACKOFF`, `MARKET_B3_COTAHIST_DIR` e `MARKET_B3_EVENTS_URL`.
  Exemplo completo em `.env.example`.
- A fonte oficial de eventos da B3 depende de `MARKET_B3_EVENTS_URL`; sem ela,
  os proventos vêm do Yahoo Finance e a API sinaliza que `data_com` é igual à
  data ex e que `data_pagamento` está indisponível.
- Índice composto de `proventos` (`ticker`, `data_com`) em
  `firestore.indexes.json`; deploy, Jobs, agendamento e diagnóstico em
  `docs/operacao-pipeline-mercado.md`.

## Pipeline de FIIs

O pacote `src/fii/` ingere cadastro e informes da CVM, relatórios gerenciais
oficiais em PDF (sem reter o PDF bruto) e, opcionalmente após o gate F0,
provedores de mercado, persistindo coleções idempotentes no Firestore e a
projeção consolidada `fii_snapshots`.

```bash
python -m src.fii.cli --incremental --escopo piloto --dry-run
python -m src.fii.cli --incremental --escopo piloto
python -m src.fii.cli --completa --escopo universo
```

- `--dry-run` não cria cliente Firestore nem exige ADC; o padrão de fontes de
  mercado é `brapi,bolsai`. BRAPI sem chave cobre HGLG11 e MXRF11; a Bolsai
  requer chave gratuita em `FII_BOLSAI_API_KEY` para consultar os demais FIIs.
- O preço com data de referência só complementa snapshots da mesma
  competência mensal; P/VP é derivado do preço de mercado dividido pelo valor
  patrimonial por cota da CVM. Os planos gratuitos não fornecem histórico
  diário suficiente para liquidez média de 21 pregões, que permanece `N/D`.
  Yahoo Finance fica fora
  deste pipeline até haver autorização expressa para coleta automatizada.
- O disparo pela UI `/gerarlista` (`POST /api/v1/fiis/refresh`, HTTP `202`)
  autentica com usuário/senha e sessão, usa trava local +
  Firestore (`fii_execucoes/lock`, `409` se ativa) e executa em
  `FII_RUNNER_BACKEND=thread` (local) ou `cloud_run_job` (Cloud Run Job
  dedicado `bazin-fii-ingest`, sem agendamento automático).
- Endpoints de leitura aditivos: `GET /api/v1/fiis`,
  `GET /api/v1/fiis/{ticker}`, `GET /api/v1/fiis/{ticker}/indicadores`,
  `GET /api/v1/fiis/{ticker}/relatorios`, `GET /api/v1/fiis/execucoes/atual` e
  `GET /api/v1/fiis/execucoes/{run_id}`. Nenhum deles faz I/O externo; falhas
  de Firestore/ADC retornam `503` com mensagem sanitizada.
- Variáveis, índices, Secret Manager, Job, operação local, custos e rollback em
  [`docs/operacao-pipeline-fiis.md`](docs/operacao-pipeline-fiis.md); exemplo
  em `.env.example`.

## Testes

```bash
python -m pytest --cov=app --cov=src --cov-report=term-missing
node --test app/tests/test_ranking_ui.js app/tests/test_asset_search.js app/tests/test_cash_yield_ui.js app/tests/test_bank_screening_ui.js app/tests/test_company_screening_ui.js app/tests/test_fii_refresh_ui.js
```

O histórico SQLite fica em `data/valuation_history.sqlite`, é criado automaticamente e não é versionado. A taxa padrão pode ser configurada pela variável `BAZIN_RATE`.

## Release Notes

> Registro das alterações do projeto. Entradas mais recentes primeiro.

### 2026-12-21 — Corrigir N/D na triagem de FIIs

- **Corrigido**: a projeção de `fii_snapshots` agora persiste `categoria` (cadastro/configuração) e `segmento` (informativo), sem derivar classe de `Segmento_Atuacao` da CVM; `alavancagem_liquida_pl_pct` é limitada a zero quando caixa/TVM supera obrigações em CRI.
- **Adicionado**: enriquecimento somente leitura de snapshots legados com cadastro `fiis/{ticker}` e indicadores da mesma competência, sem escrever no Firestore e preservando `None` para dados ausentes.
- **Corrigido**: filtro de classe na UI da triagem agora compõe com os chips de desconto, cobertura e alerta, sem ocultar registros `N/D` indevidamente; cache busting atualizado para `fii-triage.js?v=3`.
- **Documentação**: operação do pipeline de FIIs atualizada com o enriquecimento de leitura e os limites de fontes externas.

### 2026-12-20 — Complementar P/VP de FIIs com mercado

- **Adicionado**: adaptadores BRAPI e Bolsai para preços com data de referência, com proveniência por campo e validação de competência.
- **Alterado**: P/VP é derivado usando o preço do mesmo mês e o valor patrimonial da CVM; liquidez média permanece ausente sem histórico gratuito qualificado.
- **Documentação**: configurada a chave opcional `FII_BOLSAI_API_KEY`; Yahoo Finance não é usado para coleta automatizada neste pipeline.

### 2026-12-20 — Governança de release notes

- **Adicionado**: skill `release-notes` em `.opencode/skills/release-notes/SKILL.md`, obrigatória ao final de toda tarefa que altere o projeto.
- **Documentação**: seção `## Release Notes` no final do `README.md`, registro da skill no `AGENTS.md` e fluxo de trabalho atualizado em `.opencode/agents/desenvolvedor.md`.
