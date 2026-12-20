# Spec: Triagem Avançada e Alertas de Risco para FIIs

## 1. Contexto e Objetivo
O sistema **`analise-de-ativos`** precisa evoluir a análise de Fundos de Investimento Imobiliário (FIIs) para além de múltiplos simples (P/VP e Dividend Yield), incorporando **critérios estruturais de qualidade e segurança**:
- Alavancagem bruta e líquida (CRIs vs. caixa).
- Cobertura real de rendimentos pelo resultado caixa recorrente (evitando falsos positivos de DY sustentado por venda extraordinária ou queima de reserva).
- Concentração de receita por inquilino e perfil contratual (atípico vs. típico).

**Caso de referência para validação:** `ALZR11` (Relatório Gerencial — Novembro/2026).

---

## 2. Escopo

### Dentro do Escopo (v1)
- Extensão do modelo de dados de FIIs no backend (FastAPI/Pydantic) e persistência (Firestore).
- Cálculo automático de métricas derivadas e semáforo de alertas (`verde`, `amarelo`, `vermelho`).
- Endpoint de listagem com filtros por status de risco e endpoint de detalhe/criação de snapshot mensal.
- Especificação de badges e cards de triagem no frontend (React/TypeScript).

### Fora do Escopo (v1)
- Parsing automático de PDF de relatórios gerenciais (os dados serão inseridos via payload/CRUD ou importador CSV em fase futura).
- Recomendações automáticas de compra/venda ou execução de ordens.

---

## 3. Modelo de Dados

### 3.1. Coleção Firestore: `fii_snapshots`
Chave sugerida: `{ticker}_{YYYY}_{MM}` (ex.: `ALZR11_2026_11`).

| Campo | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `ticker` | `string` | Sim | Código do FII em maiúsculas (ex.: `ALZR11`) |
| `competencia` | `string` | Sim | Mês de referência (`YYYY-MM`) |
| `patrimonio_liquido` | `number` | Sim | Patrimônio líquido total (R$) |
| `valor_mercado` | `number` | Sim | Valor de mercado (R$) |
| `p_vp` | `number` | Sim | Preço / Valor Patrimonial |
| `liquidez_diaria_media` | `number` | Sim | Volume médio diário 30d (R$) |
| `qtd_ativos` | `integer` | Sim | Número de imóveis no portfólio |
| `qtd_inquilinos` | `integer` | Sim | Número de locatários distintos |
| `peso_maior_inquilino_pct` | `number` | Sim | % da receita no maior locatário |
| `receita_atipica_pct` | `number` | Sim | % da receita em contratos atípicos |
| `wale_anos` | `number` | Não | Prazo médio ponderado dos contratos |
| `passivo_total` | `number` | Sim | Total de passivos e obrigações (R$) |
| `obrigacoes_cri` | `number` | Sim | Saldo devedor em CRIs (R$) |
| `caixa_tvm` | `number` | Sim | Caixa e valores mobiliários líquidos (R$) |
| `resultado_caixa_cota` | `number` | Sim | Resultado caixa recorrente do mês (R$/cota) |
| `rendimento_distribuido_cota` | `number` | Sim | Rendimento distribuído no mês (R$/cota) |
| `reserva_acumulada_cota` | `number` | Sim | Reserva acumulada por cota (R$/cota) |
| `guidance_min_cota` | `number` | Não | Piso do guidance recorrente (R$/cota) |
| `guidance_max_cota` | `number` | Não | Teto do guidance recorrente (R$/cota) |
| `ativo_total` | `number` | Sim | Ativo total para cálculo de passivo/ativo (R$) |

---

## 4. Regras de Negócio e Métricas Calculadas

### 4.1. Fórmulas Derivadas
1. **Alavancagem Bruta (`passivo_sobre_ativo_pct`)**:
   $$\text{Passivo/Ativo (\%)} = \left(\frac{\text{passivo\_total}}{\text{ativo\_total}}\right) \times 100$$
2. **Alavancagem Líquida (`alavancagem_liquida_pl_pct`)**:
   $$\text{Dívida Líquida/PL (\%)} = \left(\frac{\max(0,\; \text{obrigacoes\_cri} - \text{caixa\_tvm})}{\text{patrimonio\_liquido}}\right) \times 100$$
3. **Cobertura de Caixa (`cobertura_caixa_pct`)**:
   $$\text{Cobertura (\%)} = \left(\frac{\text{resultado\_caixa\_cota}}{\text{rendimento\_distribuido\_cota}}\right) \times 100$$
   *(Retornar `0.0` caso `rendimento_distribuido_cota <= 0`)*
4. **Flag de Concentração (`flag_concentracao`)**:
   - `true` se `peso_maior_inquilino_pct > 12.0` **OU** (`receita_atipica_pct > 50.0` **E** `qtd_inquilinos < 15`).

### 4.2. Regras de Semáforo (Alertas)

| Indicador | `verde` | `amarelo` | `vermelho` |
| :--- | :--- | :--- | :--- |
| **Alavancagem Bruta** | $\le 10\%$ | $> 10\%$ e $\le 20\%$ | $> 20\%$ |
| **Cobertura de Caixa** | $\ge 100\%$ | $\ge 90\%$ e $< 100\%$ | $< 90\%$ |
| **Reserva Acumulada** | $\ge 1,0 \times \text{rendimento}$ | $\ge 0,2 \times \text{rendimento}$ e $< 1,0 \times$ | $< 0,2 \times \text{rendimento}$ |

---

## 5. Contrato de API (FastAPI)

### `POST /api/fiis/snapshots`
Cria ou atualiza o snapshot mensal de um FII e retorna o objeto enriquecido com métricas calculadas e status.

### `GET /api/fiis/triagem`
Lista o snapshot mais recente de cada FII.
- **Query params opcionais:**
  - `status_alavancagem`: `verde | amarelo | vermelho`
  - `status_cobertura`: `verde | amarelo | vermelho`
  - `p_vp_max`: `float`
  - `apenas_com_alerta`: `bool`

### `GET /api/fiis/{ticker}/historico`
Retorna a série histórica de snapshots de um ticker ordenados por `competencia` decrescente.

---

## 6. Requisitos de Interface (React + TypeScript)
- **Tabela de Triagem:** Exibir colunas `Ticker`, `P/VP`, `Liquidez Diária`, `Passivo/Ativo`, `Dívida Líq./PL`, `Cobertura Caixa`, `Maior Inquilino` e `Status Geral`.
- **Badges visuais:**
  - `verde`: contorno/fundo suave esmeralda.
  - `amarelo`: âmbar (ex.: "Atenção").
  - `vermelho`: vermelho (ex.: "Risco / Queima de Reserva").
- **Tooltip explicativo:** Ao passar o mouse em `Cobertura Caixa`, exibir `Resultado Caixa vs. Distribuído` e `Reserva Restante (R$/cota)`.
- **Filtros rápidos:** Chips no topo para *"Com desconto (P/VP < 1)"*, *"Cobertura >= 100%"* e *"Com alerta de risco"*.

---

## 7. Critérios de Aceitação (Teste de Referência: ALZR11 Nov/2026)
Dado o payload do `ALZR11` (Nov/2026):
- `patrimonio_liquido`: `1730814141.00`
- `obrigacoes_cri`: `544678000.00`
- `caixa_tvm`: `373288000.00`
- `passivo_total` / `ativo_total`: proporção equivalente a `18.0%`
- `resultado_caixa_cota`: `0.0709`
- `rendimento_distribuido_cota`: `0.0850`
- `reserva_acumulada_cota`: `0.0141`
- `peso_maior_inquilino_pct`: `14.0`

**Resultados esperados:**
1. `alavancagem_liquida_pl_pct` $\approx \mathbf{9.9\%}$
2. `status_alavancagem` = **`"amarelo"`**
3. `cobertura_caixa_pct` = **`83.4%`**
4. `status_cobertura` = **`"vermelho"`**
5. `flag_concentracao` = **`true`** (DuPont em 14%)
6. Endpoint `GET /api/fiis/triagem?apenas_com_alerta=true` deve incluir `ALZR11`.