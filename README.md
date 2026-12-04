# CalcEnergy
O CalcEnergy tem como objetivo desenvolver e aplicar um sistema de monitoramento do consumo energético em uma comunidade, permitindo o acompanhamento diário do uso de energia por cada equipamento. A proposta visa aumentar a consciência sobre os hábitos de consumo e identificar oportunidades para a utilização mais eficiente da energia elétrica. A iniciativa está diretamente alinhada com os Objetivos de Desenvolvimento Sustentável (ODS), contribuindo para o ODS 7 (Energia Acessível e Limpa), ODS 11 (Cidades e Comunidades Sustentáveis), ODS 12 (Consumo e Produção Sustentáveis) e ODS 13 (Ação Contra a Mudança Global do Clima), ao incentivar práticas mais sustentáveis e a redução do impacto ambiental por meio da gestão inteligente do uso energético.

## Trabalho de Conclusão de Curso

Este repositório acompanha o TCC de Engenharia da Computação da Unijorge (Salvador/BA, 2026), de Caique Barreto Magalhães, com orientação do Prof. João Guedes de Brito.

**TCC:** "CalcEnergy: monitoramento de consumo elétrico residencial com ESP32 e avaliação de acurácia", Caique Barreto Magalhães, Unijorge, 2026.

## O que há no repositório

| Pasta | Conteúdo |
|---|---|
| `calcenergy_web/` | Sistema atual: servidor Flask + SQLite, API REST, painel em tempo real, relatórios e firmware do ESP32 (ver o README da pasta) |
| `prototipo-desktop/` | Primeiro protótipo, em Python com customtkinter, sem leitura por sensor |

## Principais evoluções do sistema web

- Firmware universal para ESP32 com sensor de corrente SCT-013-020, configurado pelo próprio painel por USB (Web Serial), sem editar o código.
- Comando `ZERO`, que mede o ruído de fundo do sensor e o desconta da corrente.
- Tarifa buscada automaticamente na base de Dados Abertos da ANEEL (distribuidora, subgrupo B1, classe e subclasse Residencial, modalidade Convencional).
- Login com perfis de administrador e morador, e token por dispositivo.
- Relatório de consumo e custo por dia e por mês.

## Limitações conhecidas

O sistema calcula tensão × corrente (potência aparente) com a tensão fixa configurada no firmware, e não mede o fator de potência. A validação com wattímetro de tomada está descrita no TCC.
