# Ventogildo

App de previsão de vento para **wingfoil**, de um velejador de Brasília. Fala português do Brasil:
responda e escreva tudo (textos do app, commits) em português.

- Site (o que fica na tela de início do iPhone): https://vtgwf67fhk-max.github.io/ventogildo/
  — GitHub Pages da branch `main`, raiz do repositório. Um push na `main` publica em 1–2 min.
- Cópia no Claude: artifact `54126ac3-363a-4212-8bdd-7410a04902e4` (mesmos arquivos). Ao mudar
  `index.html`, `atualizar.py`, `ler_fontes.py` ou `wrf_meteograma.py`, atualize **os dois**: push no GitHub e
  `publish_files` no artifact (só os arquivos mudados; o artifact guarda o resto).

## Spots

| id | Spot | Cidade CPTEC (id) | Windguru previsão | Medição real |
|---|---|---|---|---|
| `lagoa-formosa` | Lagoa Formosa (GO) | Planaltina GO (2436) | spot 1352197 | estação Windguru 16542 "Pontal da Lagoa" (pico diário) |
| `paranoa` | Paranoá · Concha Acústica (DF) | Brasília (2387) | spot 30317 | INMET A001 (em terra, ~8 km do lago) |
| `cauipe` | Lagoa do Cauípe (CE), **modo viagem** | Caucaia (4749) | spot 209220 (na lagoa) | estação Windguru 2653 "Cumbuco Ocean View", na praia, a uns 5 km (pico diário) |

## Modo viagem

- **Desligado** a pedido do usuário. Para religar: `VIAGEM=true` no `index.html` e `VIAGEM = True` em `atualizar.py`
  (o `ler_fontes.py` segue este). O código e o histórico do Cauípe ficaram guardados; as regras abaixo valem quando ligado.
- Spot com `viagem:true` em `DEF`. O botão ✈ no cabeçalho entra e sai; em casa, o resumo ignora os spots de viagem.
- Link direto: `https://vtgwf67fhk-max.github.io/ventogildo/?viagem`. `renovar()` recarrega a página quando o site
  tem versão mais nova (o iPhone guarda a antiga em cache): **mude `<meta name="versao">` a cada mudança no `index.html`**.
- Único spot de viagem: Lagoa do Cauípe (só vento e Wing). A praia de Cumbuco saiu a pedido do usuário; `?viagem`,
  `?viagem=cumbuco` e quem a tinha salva abrem no Cauípe (`FORA` no `index.html`).
- As regras de praia (`mare:true`: maré calculada em `MARE`, ondas, vento da terra) seguem no código, sem spot que as use.
- Wing: mesma regra de casa (ver Regras do app); na viagem, avisa "pode não decolar" abaixo de 12 nós (`LEVE`).
- Vento da viagem = Windguru (`w`) e ECMWF (`e`, IFS-HRES 9 km, o modelo padrão do Windy, lido em outra tabela da mesma página do
  Windguru; fica em `previsao.json` → `ec`). O usuário pediu para tirar o CPTEC daqui: `fora:['c','r']` no app, `fontes: ("w", "e")` em
  `atualizar.py`; ele só fornece nuvens e chuva. O Cauípe `herda` os fatores aprendidos em
  Cumbuco (`ANTIGOS`, histórico congelado) até ter 5 dias próprios.
- Em `atualizar.py`, `aviso: False` deixa o spot fora do aviso de janela.
- O repositório e o site são públicos: não escreva dados pessoais do velejador nem datas de viagem.

## Como os dados chegam (tudo automático)

O app **não** busca CPTEC nem Windguru sozinho: lê `previsao.json` e `historico.json`.

1. Uma **tarefa agendada** do Claude ("Ventogildo leitura", a cada 3 h: 5h43, 8h43, 11h43, 14h43, 17h43 e 20h43 de Brasília) roda numa
   sessão nova no ambiente "Default" (a rede dele libera CPTEC, Windguru, `www.windguru.net` e INMET).
   Ela roda `python3 ler_fontes.py entrada.json`, que lê tudo sozinho: o JSON do CPTEC multimodelo
   por HTTP e as páginas do Windguru (tabela WG e estação 16542) num Chrome sem tela (Playwright).
   Depois roda `python3 atualizar.py entrada.json historico.json out`.
   O INMET A001 pede reCAPTCHA: o leitor tenta e, se não sair, segue sem ele.
2. `atualizar.py` também baixa e lê sozinho o **meteograma WRF** do CPTEC (imagem PNG) via
   `wrf_meteograma.py` (precisa de Pillow): mede a linha de vento e as barras de nuvens
   baixas/médias/altas. O eixo do vento muda por cidade e por rodada, e é lido dos rótulos (`_eixo`). O CPTEC não publica esses números de outro jeito.
3. A tarefa publica os dois JSON no artifact e dá push deles no GitHub.

Por que assim: em 18/12/2026 a tarefa antiga rodava num ambiente sem navegador na nuvem, sem
`add_repo` e com o CPTEC bloqueado, e não publicou nada por um dia. Não volte a depender do
navegador na nuvem nem de transcrição à mão.

Não raspe a API interna do Windguru (pede token); use só o que a página mostra.

## Fontes e o modelo que aprende

- `c` = CPTEC multimodelo ("Multi"), `w` = Windguru ("WG"), `r` = WRF do meteograma.
- `e` = ECMWF (IFS-HRES 9 km), outra tabela da página do Windguru, lido em todos os spots. Em casa é só comparação: aparece na
  grade e na Precisão, e só entra na Final se `aprender()` o escolher (≥10 dias comparados e erro pelo menos 0,2 nó menor com ele).
  O Paranoá não tem medição, então lá ele fica sempre de fora.
- `historico.json`: `prev` (pico previsto na véspera por fonte, 9h–18h), `med` (pico medido),
  `ajuste` (fator por fonte), `modelo` (mistura aprendida), `clima` (vento médio por hora da Lagoa).
- `aprender()` em `atualizar.py`: com ≥5 dias completos, testa média simples, pesos por acerto,
  "melhores" (fator puxado para 1 e sem as fontes que erram mais de 25% além da melhor) e (≥12 dias) regressão ridge sem intercepto; escolhe pela validação deixa-um-de-fora; dias
  recentes pesam mais (meia-vida 20 dias). Resultado em `modelo[spot].coef`.

## Regras do app (index.html)

- Linha **Final** = vento médio (número grande) e rajada (pequeno). Antes de aprender, é a média
  das fontes; depois, `Σ coef × fonte`. Rajada final = final × (rajada/média do Windguru na hora;
  se faltar, da estação; senão 1,4), limitada entre 1,15 e 2.
- Cor segue a Final arredondada: **≥10 nós "Pode ir"** (verde), **7–9 "Arriscado ir"** (amarelo),
  **≤6 "Fique em casa"** (vermelho). "Fique em casa" é só para vento fraco.
- "Pode ir" vira "Arriscado ir" com muitas nuvens baixas/médias (≥50%), chuva provável (≥70%) ou
  rajada final acima do máximo do spot (30 nós).
- Qual Wing levar (6.5 ou 5.0, `WINGS`), em todos os spots, hora a hora (`wingH`): a 5.0 a partir de `troca` nós de média
  (`TROCA`, 15, calibrado com sessões reais) ou de `troca + 7` de rajada, esta só com média de 12 ou mais (`LEVE`), porque nos lagos
  de Brasília a rajada chega ao dobro da média. Se a janela pede as duas, mostra o horário de cada uma. `troca` é ajustável em Spots.
- Nuvens por altura vêm do WRF; se faltar, do GFS via Open-Meteo (buscado pelo navegador).
  Nuvens baixas/médias atrapalham o vento; céu limpo ou só nuvens altas ajudam.
- Direção mostrada com seta **e** letras (N, NNE, NE, ENE, L, ESE, SE, SSE, S, SSO, SO, OSO, O, ONO, NO, NNO).
- Nada de anotação manual: o usuário quer tudo automático.
- Visual inspirado em Brasília (azul cobalto `#1747a6`, rosa ipê, azulejos, Ponte JK); a
  caricatura do usuário (`caricatura.png`) é o logo e o ícone (`icone2-*.png`, `manifest.webmanifest`). O iPhone guarda o ícone pelo endereço:
  ao trocar a imagem, mude o nome do arquivo. Os `icon-*.png` antigos ficam para atalhos já criados.

## Testar

`python3 -m http.server 8766` na raiz e abrir com Playwright (tela de 390 px, claro e escuro).
Para testar `atualizar.py` sem navegador: `echo '{}' > e.json`, copie `previsao.json` para
`out/previsao_atual.json` e rode `python3 atualizar.py e.json historico.json out` (ele reaproveita
os dados anteriores e lê o WRF). Não commite os JSON gerados em teste.
