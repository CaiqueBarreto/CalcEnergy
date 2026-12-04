# Simulando o ESP32 no Wokwi (sem precisar de placa física)

O [Wokwi](https://wokwi.com) simula um ESP32 real rodando dentro do navegador,
incluindo WiFi. Isso é ótimo para demonstrar a integração completa
(sensor → ESP32 → WiFi → API Flask → banco → dashboard) na banca do TCC,
sem depender de hardware físico funcionar ao vivo.

## A pegadinha: localhost

O ESP32 simulado do Wokwi roda **no servidor do Wokwi, na nuvem**, dentro do
seu navegador — ele não está fisicamente no seu computador. Isso significa
que ele **não consegue** acessar `http://localhost:5000`, porque "localhost"
para ele seria o próprio servidor do Wokwi, não o seu PC.

A solução é expor seu Flask local para a internet temporariamente, usando um
túnel. A ferramenta mais simples para isso é o **ngrok**.

## Passo a passo

### 1. Rode o Flask normalmente

```bash
python app.py
```

Confirme que está funcionando em `http://localhost:5000`.

### 2. Instale e rode o ngrok

1. Crie uma conta gratuita em https://ngrok.com e siga as instruções de
   instalação para o seu sistema (Windows/Mac/Linux) — é só baixar um
   executável.
2. Autentique uma única vez com o token que o site te dá:
   ```bash
   ngrok config add-authtoken SEU_TOKEN_AQUI
   ```
3. Com o Flask já rodando na porta 5000, em **outro terminal**, rode:
   ```bash
   ngrok http 5000
   ```
4. O ngrok vai mostrar algo como:
   ```
   Forwarding   https://a1b2-200-100-50-1.ngrok-free.app -> http://localhost:5000
   ```
   Copie essa URL `https://....ngrok-free.app` — é o seu servidor local,
   agora acessível pela internet.

⚠️ Enquanto o túnel do ngrok estiver aberto, qualquer pessoa com esse link
consegue acessar seu Flask local. Para uma demonstração de TCC tudo bem,
mas não deixe rodando indefinidamente depois.

### 3. Configure o sketch do Wokwi

1. Abra `wokwi/sketch_wokwi.ino` neste projeto.
2. Troque a linha:
   ```cpp
   const char* SERVER_URL = "https://SUA-URL-DO-NGROK.ngrok-free.app/api/leitura";
   ```
   pela URL que o ngrok te deu, mantendo o `/api/leitura` no final. Exemplo:
   ```cpp
   const char* SERVER_URL = "https://a1b2-200-100-50-1.ngrok-free.app/api/leitura";
   ```
3. Confirme que `NOME_DISPOSITIVO` é **exatamente igual** a algum dispositivo
   já cadastrado na aba "Dispositivos" do site (ex: `"Geladeira"`).

### 4. Crie o projeto no Wokwi

1. Acesse https://wokwi.com/projects/new/esp32
2. Na aba do código (`sketch.ino`), apague o conteúdo padrão e cole o
   conteúdo de `wokwi/sketch_wokwi.ino` (já com a SERVER_URL trocada).
3. Clique no ícone de diagrama (`diagram.json`) e substitua o conteúdo pelo
   de `wokwi/diagram.json` — isso monta automaticamente o ESP32 com um
   potenciômetro ligado ao pino analógico.
4. Clique no botão verde ▶ (**Start Simulation**).
5. No monitor serial do Wokwi, você deve ver:
   ```
   Conectando ao WiFi (Wokwi-GUEST)....
   WiFi conectado! IP: ...
   Enviado: {"dispositivo":"Geladeira","potencia_watts":...}  ->  resposta HTTP: 200
   ```
6. Arraste o botão do potenciômetro no diagrama — o valor de potência enviado
   muda, simulando o consumo do aparelho variando.

### 5. Veja no dashboard

Com o simulador rodando, abra `http://localhost:5000` no navegador (logado)
— o painel deve atualizar sozinho a cada 5 segundos com as leituras vindas
do ESP32 simulado, junto com o gráfico de potência instantânea.

## Resumo do que cada peça faz

| Peça | Papel |
|---|---|
| **Wokwi** | Simula o ESP32 + sensor (potenciômetro) rodando no navegador |
| **ngrok** | Cria um túnel público até o seu Flask local |
| **sketch_wokwi.ino** | Código que roda "dentro" do ESP32 simulado, lê o pino analógico e envia HTTP POST |
| **Flask (`/api/leitura`)** | Recebe a leitura e grava no banco, exatamente como receberia de um Arduino real |

## Quando tiver o ESP32 físico de verdade

Troque o Wokwi pelo hardware real: grave `arduino/leitura_energia.ino`
(com o sensor ACS712 de verdade) na placa. Nesse caso, como o ESP32 físico
estará na **mesma rede WiFi** do seu computador, você usa o IP local do PC
(ex: `192.168.0.100`) em vez da URL do ngrok — não precisa mais de túnel,
o ngrok é só necessário para a simulação no navegador.
