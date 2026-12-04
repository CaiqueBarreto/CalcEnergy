/*
  sketch_wokwi.ino
  -----------------
  Versão do código do ESP32 pronta para rodar no simulador Wokwi
  (https://wokwi.com), sem precisar de nenhuma placa física.

  Como o Wokwi ainda não tem um sensor de corrente (ACS712) simulado,
  usamos um POTENCIÔMETRO virtual no lugar: ao girar o potenciômetro na
  simulação, o valor lido no pino analógico varia — exatamente como a
  potência de um aparelho variaria na vida real (ex: geladeira ligando/
  desligando o compressor). Isso permite demonstrar o fluxo completo
  (sensor -> ESP32 -> WiFi -> API -> banco -> dashboard) na banca, sem
  precisar montar o circuito físico.

  IMPORTANTE — o simulador do Wokwi roda no navegador e tem acesso à
  internet real através da rede virtual "Wokwi-GUEST", mas NÃO enxerga
  a rede local do seu computador (não alcança "localhost"). Por isso,
  para o ESP32 simulado conseguir enviar os dados para o seu Flask
  rodando localmente, você precisa expor o servidor com um túnel
  público (ngrok é o mais simples). Veja o passo a passo no
  wokwi/README_WOKWI.md.

  Como usar:
    1. Acesse https://wokwi.com/projects/new/esp32
    2. Substitua o conteúdo do sketch.ino por este arquivo
    3. Na aba "diagram.json", cole o conteúdo de wokwi/diagram.json
    4. Ajuste SERVER_URL abaixo com a URL pública do seu ngrok
    5. Clique em "Start Simulation" (▶) e arraste o potenciômetro
*/

#include <WiFi.h>
#include <HTTPClient.h>

// ---------------------- CONFIGURAÇÕES ----------------------
// No Wokwi, use a rede virtual especial abaixo — ela já tem acesso à
// internet real, sem precisar de senha nem configurar roteador nenhum.
const char* WIFI_SSID     = "Wokwi-GUEST";
const char* WIFI_PASSWORD = "";

// Troque pela URL pública gerada pelo ngrok (ex: https://abcd-1234.ngrok-free.app)
// + o caminho da API. NÃO use "localhost" aqui, o simulador não alcança.
const char* SERVER_URL = "https://SUA-URL-DO-NGROK.ngrok-free.app/api/leitura";

// Nome exatamente igual ao cadastrado na aba "Dispositivos" do CalcEnergy
const char* NOME_DISPOSITIVO = "Geladeira";

const int PINO_POTENCIOMETRO = 34;   // pino analógico ligado ao SIG do potenciômetro
const float POTENCIA_MAXIMA_W = 2500.0; // potência simulada quando o pot está no máximo

const unsigned long INTERVALO_MS = 5000; // envia uma leitura a cada 5s
// -------------------------------------------------------------

void conectarWiFi() {
  Serial.print("Conectando ao WiFi (Wokwi-GUEST)");
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\nWiFi conectado! IP: " + WiFi.localIP().toString());
}

// Lê o potenciômetro (0-4095 no ESP32) e converte para uma potência simulada em watts
float lerPotenciaSimulada() {
  int leitura = analogRead(PINO_POTENCIOMETRO);       // 0 a 4095
  float proporcao = leitura / 4095.0;                  // 0.0 a 1.0
  return proporcao * POTENCIA_MAXIMA_W;
}

void enviarLeitura(float potenciaWatts) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("WiFi desconectado, tentando reconectar...");
    conectarWiFi();
  }

  HTTPClient http;
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");

  String payload = String("{\"dispositivo\":\"") + NOME_DISPOSITIVO +
                    "\",\"potencia_watts\":" + String(potenciaWatts, 2) +
                    ",\"intervalo_segundos\":" + String(INTERVALO_MS / 1000.0, 1) + "}";

  int codigoResposta = http.POST(payload);

  Serial.print("Enviado: ");
  Serial.print(payload);
  Serial.print("  ->  resposta HTTP: ");
  Serial.println(codigoResposta);

  if (codigoResposta <= 0) {
    Serial.println("Dica: confira se SERVER_URL foi trocado pela URL do ngrok e se o ngrok/Flask estão rodando.");
  }

  http.end();
}

void setup() {
  Serial.begin(115200);
  analogReadResolution(12); // ESP32: 12 bits (0-4095)
  conectarWiFi();
}

void loop() {
  float potenciaW = lerPotenciaSimulada();
  enviarLeitura(potenciaW);
  delay(INTERVALO_MS);
}
