Auditoria de layout — Análise Ativos
Base: HTML/CSS/JS dos 8 templates e app/static/styles.css. Não houve captura de browser; diagnosis é por código.
Pontos fortes
- Sistema consistente: .app-shell (max 1240px), .topbar, .section-heading, .panel, .metric-card, tabelas padronizadas.
- Tema claro/escuro via tokens, prefers-reduced-motion, :focus-visible, aria-live, skeleton, aria-sort, <dialog> nativo.
- Breakpoints 850/620px com grids que colapsam corretamente.
Transversal (desktop + mobile)
#	Problema	Evidência	Impacto
1	Nav esconde 2 ferramentas. Calculadora e Cash-yield não estão no menu; só se acham por link dentro do screener ou por URL direta.	index.html:20-26, cash_yield.html:20-26	Descoberta baixa
2	** Estado ativo invisível.** aria-current="page" existe, mas não há regra CSS .main-nav a[aria-current].	styles.css:63-65	Desorientação
3	Duas "homes". Brand link → /empresas com aria-label="...início", mas / e /noticias servem home.html.	home.html:13	IA contraditória
4	FOUC de tema. HTML fixa data-theme="dark"; localStorage aplicado depois (JS defer). Quem escolheu light vê flash escuro. <meta theme-color> fixo #f3f7fb mesmo no dark.	app.js:481-485, templates :6	Mobile: barra do browser com cor errada
5	Variáveis CSS inexistentes. .news-filter usa var(--surface-soft) e var(--text) — não definidas em :root nem no dark.	styles.css:248	Pills de categoria sem fundo/cor previsível
6	color-scheme: light só em :root, tokens dark vão no body. Controles nativos (scrollbar, inputs) ficam no tema errado.	styles.css:1-35	Inconsistência visual
7	Contraste fraco: .status-badge.justa (#b48b0d + #fff ≈ 3.4:1), .cara (#e58328 + #fff ≈ 2.6:1), .score-regular (#9e7408).	styles.css:124-125, 356	Falha WCAG AA em texto pequeno
8	Tabelas largas sem âncora. white-space: nowrap + overflow-x:auto, sem coluna sticky, sem paginação, sem hint de swipe. Empresas tem 16 colunas, FIIs 12.	styles.css:165-168	Perde referência ao rolar
9	colspan errado no empty state do screener: 13, mas 16 colunas (3 ocultas aparecem via "Exibir preço teto").	company_screening.html:158	Layout quebrado ao ativar colunas
10	Hierarquia confusa: calculadora se autodenomina "Ferramenta secundária" e manda voltar ao screener, mas é o produto-título ("Preço Justo Bazin").	index.html:35-37	Prioridade de tarefa incerta
Desktop
- Screener de empresas (16 colunas em 1240px): congelar Ticker/Empresa (sticky left), colunas primárias visíveis e mover ROIC/CAGR/Margem/Dívida/P/L/P/VP para um painel "Detalhes" expansível por linha. Alternar densidade (compacto/confortável).
- Ordenação: só mostra ▲/▼ quando ativa; coluna ordenável não tem affordance no repouso. Adicionar ícone de seta fantasma + estado de carregamento no clique.
- Comparação: 4 <th> fixos ("Ativo 2/3/4") mesmo com 1 ativo. Ocultar colunas vazias e adicionar botão "+ adicionar ativo" até 4.
- Filtros: 12 sliders com padrão no máximo (P/L 30, Dívida 10) parecem "filtro ativo" mas não filtram. Usar valor neutro explícito ou chips "Filtros ativos: 3" + "X de Y empresas" junto ao botão Aplicar.
- FIIs: "Salvar combinação" dentro do form, mas "Nome da combinação" em painel separado abaixo → quebra de proximidade. Mover nome para dentro do bloco de salvar.
- Bancos: placeholder 1,5 em input[type=number] — o navegador espera 1.5. Corrigir para 1.5.
- Gráficos: Chart.js via CDN externo, sem fallback. Adicionar tabela de dados já presente como fallback visível se o CDN falhar.
- Modais: botão "Fechar" no topo do conteúdo rolável desaparece ao rolar. Tornar sticky no header do painel.
- Páginas longas: metodologia e calculadora não têm sumário fixo. jump-links existe só na metodologia; estender à calculadora (Âncora: Parâmetros / Resultado / Comparação / Histórico).
Mobile (≤620px)
- Topbar come 2–3 linhas (brand + toggle, nav em scroll horizontal com border-top). Em 375px isso empurra o conteúdo ~90px. Trocar por ícone de menu + drawer, ou bottom nav com 5 itens (limite recomendado).
- Nav sem indicador de scroll: overflow-x:auto com justify-content:flex-start, sem fade lateral. Usuário não sabe que há mais abas.
- Touch targets abaixo de 44px:
- .main-nav a → ~36px (10px 9px, 12px)
- .info → 15×15px
- .sort-button → padding:0
- .rate-suggestion → ~28px
- .table-action → 32px
- Expandir área de toque sem mudar bounds visuais.
- title não funciona no touch. Os info (15px) e os tooltips de Preço teto/FIIs ficam inacessíveis. Substituir por <button> com popover/tooltip controlado por JS.
- Tabelas: 16 colunas → ~2 visíveis. Sticky na primeira coluna + swipe hint + paginação (20–30 linhas) ou cartões empilhados no mobile. thead sticky também ajuda.
- Tema: após esconder .theme-label, sobra só o glifo ◐ — ambíguo e sem tooltip em touch. Usar SVG sol/lua.
- Modal: max-height: calc(100vh - 24px) ok, mas falta overscroll-behavior: contain (scroll vaza para a página) e fechar sticky.
- Listas longas: cash-yield (30) e empresas (centenas) sem paginação/virtualização → custo de rolagem alto.
- Indicadores por cor apenas (.indicator-excelente/bom/regular/ruim): adicionar texto/ícone ou aria-label, não só a cor.
Priorização
P	Ação	Esforço	Ganho
P0	Nav: incluir Calculadora + Cash-yield, estilizar aria-current, alinhar brand/home	Baixo	Alto
P0	Corrigir --surface-soft/--text, color-scheme, contraste dos badges	Baixo	Alto
P0	Tema sem FOUC + theme-color dinâmico + default por prefers-color-scheme	Médio	Alto
P0	Touch targets ≥44px + tooltips acessíveis no mobile	Médio	Alto
P1	Tabelas: sticky primeira coluna + thead + swipe hint + paginação	Médio	Alto
P1	Unificar lógica de tema (6 JS → 1 módulo compartilhado)	Médio	Médio
P1	Corrigir colspan, placeholders de número, proximidade "Salvar combinação"	Baixo	Médio
P1	Ocultar colunas vazias na comparação; fallback dos gráficos	Baixo	Médio
P2	Menu drawer/bottom nav; densidade de tabelas no desktop; sticky close nos modais	Alto	Médio