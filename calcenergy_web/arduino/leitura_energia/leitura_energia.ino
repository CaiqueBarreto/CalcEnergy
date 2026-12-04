/*
  leitura_energia.ino
  --------------------
  Código para ESP32 (ou ESP8266, com pequenos ajustes) que lê um sensor de
  corrente ACS712 conectado a um dispositivo elétrico, calcula a potência
  aproximada e envia a leitura via WiFi (HTTP POST) para o servidor Flask
  do CalcEnergy, no endpoint /api/leitura.

  MONTAGEM (exemplo com ACS712 30A):
    - VCC do ACS712  -> 3.3V ou 5V (conforme o módulo)
    - GND do ACS712  -> GND do ESP32
    - OUT do ACS712  -> pino analógico (ex: GPIO34 no ESP32)
    - O dispositivo monitorado passa em série pelo sensor (corrente de carga)

  IMPORTANTE (segurança): a instalação em série com a rede elétrica de
  110V/220V deve ser feita por alguém com conhecimento técnico, com o
  circuito desligado, e idealmente através de um módulo de sensor pronto
  (como o SCT-013 com transformador de corrente, mais seguro que ligar o
  ACS712 diretamente na rede AC). Para o TCC, uma alternativa segura é usar
  uma fonte DC de bancada simulando a carga, ou o simulador Python
  (simulador_arduino.py) para a demonstração em banca.

  Ajuste as constantes WIFI_SSID, WIFI_PASSWORD e SERVER_URL antes de gravar.
*/

#include <WiFi.h>          // Para ESP8266 use: #include <ESP8266WiFi.h>
#include <HTTPClient.h>

// ---------------------- CONFIGURAÇÕES ----------------------
const char* WIFI_SSID     = "NOME_DA_SUA_REDE";
const char* WIFI_PASSWORD = "SENHA_DA_SUA_REDE";

// IP do computador rodando o Flask (python app.py) na mesma rede local.
// Descubra com "ipconfig" (Windows) ou "ifconfig"/"ip a" (Linux/Mac).
const char* SERVER_URL = "http://192.168.0.100:5000/api/leitura";

// Nome exatamente igual ao cadastrado na aba "Dispositivos" do CalcEnergy
const char* NOME_DISPOSITIVO = "Geladeira";

const int PINO_SENSOR = 34;        // pino analógico do ACS712 (ESP32)
const float TENSAO_REDE = 127.0;   // ajuste para 220.0 se sua rede for 220V
const float SENSIBILIDADE_MV_A = 66.0; // mV/A do ACS712 (66 para 30A, 100 para 20A, 185 para 5A)
const float TENSAO_REFERENCIA = 3.3;   // tensão de referência do ADC do ESP32
const int RESOLUCAO_ADC = 4095;        // 12 bits no ESP32

const unsigned long INTERVALO_MS = 5000; // envia uma leitura a cada 5s
// -------------------------------------------------------------

void conectarWiFi() {
  Serial.print("Conectando ao WiFi");
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\nWiFi conectado! IP: " + WiFi.localIP().toString());
}

// Lê o sensor várias vezes para calcular a corrente RMS aproximada
float lerCorrenteRMS() {
  const int amostras = 700;
  double soma = 0, somaQuad = 0;
  for (int i = 0; i < amostras; i++) {
    int leitura = analogRead(PINO_SCT);
    soma += leitura;
    somaQuad += (double)leitura * leitura;
    delayMicroseconds(150);
  }
  double media = soma / amostras;
  double variancia = somaQuad / amostras - media * media;
  if (variancia < 0) variancia = 0;
  float rmsCounts = sqrt(variancia);
  Serial.print("ADC medio: ");
  Serial.println(media);   // deve ficar perto de 2048
  float rmsVolts = (rmsCounts / RESOLUCAO_ADC) * TENSAO_REFERENCIA;
  return rmsVolts * CALIBRACAO_AMPERES_POR_VOLT;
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

  http.end();
}

void setup() {
  Serial.begin(115200);
  analogReadResolution(12); // ESP32: 12 bits
  conectarWiFi();
}

void loop() {
  float correnteA = lerCorrenteRMS();
  float potenciaW = correnteA * TENSAO_REDE;

  enviarLeitura(potenciaW);

  delay(INTERVALO_MS);
}
