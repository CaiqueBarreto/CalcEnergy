# CalcEnergy Web

Sistema de monitoramento de consumo energético residencial/comunitário,
desenvolvido para o TCC de Engenharia da Computação. Versão web do projeto
original em desktop (customtkinter), agora com:

- Painel em tempo real (dashboard) atualizado automaticamente
- API REST em Flask + banco SQLite
- Integração com Arduino/ESP32 via HTTP (ou simulador, para testar sem hardware)
- Relatório histórico agrupado por dia, com custo (R$) calculado pela tarifa

Alinhado aos ODS 7, 11, 12 e 13.

## 0. Login

O sistema agora exige login. Na primeira vez que você roda `python app.py`,
um usuário administrador é criado automaticamente no banco:

- **Usuário:** `admin`
- **Senha:** `123456`

⚠️ Troque essa senha antes de usar o projeto fora do ambiente de testes/TCC
(veja `db.alterar_senha(usuario_id, nova_senha)` em `database.py`, ou crie uma
tela de "trocar senha" como evolução do projeto).

Os endpoints `GET /api/dispositivos` e `POST /api/leitura` continuam
**públicos de propósito** — são os que o Arduino/ESP32/simulador usam, e eles
não têm como fazer login via sessão de navegador. Todo o resto (páginas e
demais rotas da API) exige estar logado.

### Tipos de usuário

- **Administrador** — acessa a página `/usuarios`, onde pode criar novos
  usuários (comuns ou administradores) e remover usuários. Só um admin pode
  criar outro admin.
- **Usuário comum (morador)** — acessa o dashboard, lançamento manual e
  relatório, mas não vê a página de gestão de usuários.

Qualquer pessoa pode se cadastrar sozinha em `/cadastro` — mas esse cadastro
público **sempre** cria um usuário comum; não existe forma de virar admin por
ali (o backend ignora qualquer tentativa de mandar `tipo: admin` nesse
formulário). Promover alguém a admin só é possível por quem já é admin, pela
tela `/usuarios`.

## 1. Estrutura do projeto

```
calcenergy_web/
├── app.py                     # servidor Flask (rotas + API REST)
├── database.py                # camada de acesso ao SQLite
├── aneel_tarifa.py            # busca automática de tarifa na base da ANEEL
├── requirements.txt
├── templates/                 # páginas HTML (dashboard, dispositivos, etc.)
├── static/                    # CSS e JS
├── simulador_arduino.py       # simula um Arduino/ESP32 (sem hardware)
├── ponte_serial_arduino.py    # ponte USB p/ Arduino Uno/Nano (sem WiFi)
├── arduino/
│   ├── calcenergy_esp32/      # firmware universal ESP32 + SCT-013-020 (usado no TCC)
│   └── leitura_energia/       # sketch anterior (ACS712)
└── wokwi/
    ├── diagram.json           # circuito (ESP32 + potenciômetro) p/ o Wokwi
    ├── sketch_wokwi.ino        # sketch adaptado p/ rodar no simulador
    └── README_WOKWI.md         # passo a passo da simulação (com ngrok)
```

## 2. Rodando o site

```bash
cd calcenergy_web
pip install -r requirements.txt
python app.py
```

Acesse **http://localhost:5000** no navegador. Isso abre:

- **Dashboard** (`/`) — potência instantânea, consumo/custo do dia, gráfico em
  tempo real (atualiza a cada 5s via `fetch`/polling em `/api/ultimas-leituras`).
- **Lançar Consumo** (`/monitorar`) — telas de entrada manual de horas ligado
  (equivalente à tela "Monitorar Dispositivos" do app desktop original).
- **Dispositivos** (`/dispositivos`) — cadastrar/remover aparelhos e marcar
  quais estão "vinculados ao Arduino" (aparecem com leitura ao vivo no dashboard).
- **Relatório** (`/relatorio`) — histórico agrupado por dia, com opção de apagar
  registros.

## 3. Simulando o ESP32 no Wokwi (direto no navegador, sem instalar nada)

Além do `simulador_arduino.py` (item 4 abaixo), agora também dá pra simular
um **ESP32 de verdade rodando no [Wokwi](https://wokwi.com)**, com WiFi e
tudo, sem precisar de nenhuma placa física. Isso é ótimo para mostrar na
banca como a peça de hardware realmente funcionaria.

Todos os arquivos estão em `wokwi/`. O passo a passo completo — incluindo
como conectar o ESP32 simulado (que roda na nuvem do Wokwi) ao seu Flask
local usando `ngrok` — está em **`wokwi/README_WOKWI.md`**.

## 4. Simulando o Arduino via script Python (alternativa mais simples)

Com o servidor (`app.py`) já rodando, em **outro terminal**:

```bash
python simulador_arduino.py
```

Isso simula um Arduino/ESP32 medindo a potência de todos os dispositivos
cadastrados, com flutuações realistas (ex: geladeira ligando/desligando o
compressor), e envia os dados via HTTP para `/api/leitura` — o dashboard
atualiza sozinho. Você pode restringir a simulação a alguns aparelhos e mudar
o intervalo de envio:

```bash
python simulador_arduino.py --dispositivos "Geladeira,TV" --intervalo 3
```

Isso é útil tanto para desenvolver/testar quanto para **apresentar o projeto
na banca** sem depender do hardware funcionar ao vivo.

## 5. Conectando um Arduino/ESP32 de verdade

Existem dois caminhos, dependendo da placa:

### 4.1 ESP32 ou ESP8266 (têm WiFi) — recomendado

1. Monte o sensor de corrente (ex: **ACS712** ou, mais seguro para 110/220V,
   um **SCT-013** com transformador de corrente) no dispositivo a monitorar.
2. Abra `arduino/leitura_energia.ino` na Arduino IDE.
3. Edite `WIFI_SSID`, `WIFI_PASSWORD` e `SERVER_URL` (IP do computador rodando
   o Flask na sua rede local — descubra com `ipconfig`/`ifconfig`).
4. Verifique se `NOME_DISPOSITIVO` é **exatamente igual** ao nome cadastrado
   na aba Dispositivos do site.
5. Grave o sketch na placa. Ela passará a enviar leituras HTTP POST direto
   para `/api/leitura` — sem precisar de nenhum script Python extra.

⚠️ **Segurança**: ligar um sensor em série com a rede elétrica 110V/220V exige
cuidado e, idealmente, um transformador de corrente (não-invasivo) em vez de
conectar o ACS712 diretamente na fiação AC. Para a demonstração da banca, uma
alternativa segura é usar uma fonte DC de bancada como carga de teste, **ou**
simplesmente usar o simulador Python (item 3).

### 4.2 Arduino Uno/Nano/Mega (sem WiFi)

Como essas placas não têm WiFi, elas não conseguem falar HTTP diretamente.
Solução: o Arduino lê o sensor e imprime uma linha JSON na Serial (USB); um
script Python no computador lê essa porta serial e repassa para a API Flask.

1. No sketch do Arduino, a cada leitura, envie por `Serial.println(...)`:
   ```
   {"dispositivo":"Geladeira","potencia_watts":243.5,"intervalo_segundos":5}
   ```
2. No computador (com o Flask já rodando):
   ```bash
   pip install pyserial
   python ponte_serial_arduino.py --porta COM3        # Windows
   python ponte_serial_arduino.py --porta /dev/ttyUSB0  # Linux
   ```

## 6. Como funciona o cálculo de energia

- **Lançamento manual**: `consumo (kWh) = potência nominal (W) × horas ligado / 1000`.
- **Leitura do Arduino/simulador**: a placa envia a **potência instantânea
  medida** (W) a cada intervalo (ex: 5s). O backend converte isso em energia:
  `consumo (kWh) = potência (W) × (intervalo em horas) / 1000`, e vai
  acumulando ao longo do dia — assim o sistema reflete o uso real do
  equipamento, não apenas uma estimativa com a potência de placa.
- O **custo** é sempre `consumo (kWh) × tarifa (R$/kWh)`, configurável em
  `app.py` (`TARIFA_KWH`).

## 8. Tarifa automática (busca oficial na ANEEL)

Em vez de um valor de tarifa fixo no código, o sistema agora guarda a tarifa
(R$/kWh) **por mês**, editável na página `/tarifa` (só admin vê essa opção
no menu).

Duas formas de definir a tarifa do mês:

1. **Busca automática** — o botão "Buscar na ANEEL agora" baixa e lê a base
   pública de **Dados Abertos da ANEEL** (Agência Nacional de Energia
   Elétrica), que traz as tarifas homologadas de todas as distribuidoras do
   Brasil, atualizadas oficialmente todo mês:
   https://dadosabertos.aneel.gov.br/dataset/tarifas-distribuidoras-energia-eletrica

   Você só precisa informar a sigla da sua distribuidora (ex: `COELBA`,
   `CEMIG-D`, `LIGHT`, `ENEL SP`). O sistema soma a Tarifa de Energia (TE) +
   Tarifa de Uso do Sistema de Distribuição (TUSD) do subgrupo B1
   (residencial, modalidade convencional) e converte para R$/kWh.

   ⚠️ Esse valor **não inclui ICMS nem bandeira tarifária**, que variam por
   estado e mês — então pode ficar um pouco abaixo do valor final da sua
   conta de luz. Para bater exatamente com a conta, use a opção manual.

2. **Manual** — digite o valor exato de R$/kWh que veio na sua conta de luz
   (normalmente perto do campo "Tarifa com tributos" ou no detalhamento da
   fatura) e o mês de referência.

Cada mês fica registrado no histórico da própria página `/tarifa`, com a
origem (`ANEEL` ou `Manual`). Se um mês novo começar sem nenhuma tarifa
cadastrada, o sistema continua usando a última tarifa definida, até você
atualizar de novo.

## 9. Ideias para expandir no TCC

- Trocar o polling do dashboard por WebSocket (Flask-SocketIO) para atualização
  instantânea em vez de a cada 5s.
- Adicionar autenticação simples para múltiplas residências monitoradas
  (alinhado ao caráter "comunidade" do projeto).
- Exportar relatórios em PDF/CSV.
- Alertas quando o consumo diário ultrapassar um limite definido pelo usuário.
- Comparativo mês a mês com gráfico de barras (Chart.js já está incluso).
