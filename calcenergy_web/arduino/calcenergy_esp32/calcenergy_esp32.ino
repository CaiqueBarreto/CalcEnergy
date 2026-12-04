/*
 * CalcEnergy - firmware universal ESP32 + SCT-013-020 (20 A / 1 V)
 *
 * Grave este código UMA vez (Arduino IDE, placa "ESP32 Dev Module"). Não precisa de bibliotecas extras.
 * Depois, ligue o ESP32 por USB no computador do sistema e, na tela
 * Dispositivos > Configurar ESP32, informe só o nome e a senha do Wi-Fi.
 * O site envia tudo pela USB (endereço do servidor incluso) e o ESP32 guarda na memória.
 *
 * Comandos aceitos pela serial (115200), um por linha - o site usa estes:
 *   WIFI:nome|senha     SERVER:http://ip:5000     TOKEN:xxxx
 *   CALIB:20 (A por volt; SCT-013-020 = 20)   TENSAO:127 (medida com o wattimetro)   VOLTAS:10 (voltas do fio no grampo)
 *   ZERO (com NADA no grampo: mede o ruído de fundo do sensor e passa a descontá-lo)
 *   STATUS              CLEAR (apaga a configuração)
 */
#include <WiFi.h>
#include <HTTPClient.h>
#include <Preferences.h>

const int PINO_SENSOR = 34;     // saída do SCT-013 (com divisor de 1,65 V)
// Janela de medição: número INTEIRO de ciclos da rede, controlada por micros().
// 50 ciclos a 60 Hz = 833.333 us. Com 1.480 amostras fixas a janela não fechava ciclos inteiros
// (0,89 s = 53,3 ciclos), o que deixa a conta do valor eficaz com um resto de ciclo.
const unsigned long CICLOS_JANELA = 50;
const unsigned long FREQ_REDE_HZ  = 60;
const unsigned long JANELA_US     = CICLOS_JANELA * 1000000UL / FREQ_REDE_HZ;   // 833.333 us
const int AMOSTRAS_MAX = 2000;      // limite de segurança do buffer
unsigned long janelaRealUs = 0;     // duração real da última janela (medida com micros())
int nAmostras = 0;                  // amostras coletadas na última janela

Preferences prefs;
String ssid, senha, servidor, token;
float tensao = 127, calib = 20, voltas = 1, intervalo = 5;
float zeroV = 0;                    // ruído de fundo do sensor (V RMS), medido com o comando ZERO
unsigned long ultimoEnvio = 0, ultimaTentativaWifi = 0;
String linha;

void carregar() {
  prefs.begin("calcenergy", true);
  ssid = prefs.getString("ssid", ""); senha = prefs.getString("senha", "");
  servidor = prefs.getString("url", ""); token = prefs.getString("token", "");
  tensao = prefs.getFloat("tensao", 127); calib = prefs.getFloat("calib", 20); voltas = prefs.getFloat("voltas", 1);
  zeroV = prefs.getFloat("zero", 0);
  prefs.end();
}
void salvarTexto(const char* k, const String& v) { prefs.begin("calcenergy", false); prefs.putString(k, v); prefs.end(); }
void salvarNum(const char* k, float v) { prefs.begin("calcenergy", false); prefs.putFloat(k, v); prefs.end(); }

void conectarWifi() {
  if (ssid.length() == 0) return;
  WiFi.mode(WIFI_STA);
  WiFi.begin(ssid.c_str(), senha.c_str());
  ultimaTentativaWifi = millis();
}

void status() {
  Serial.printf("STATUS wifi=%s ssid=%s ip=%s servidor=%s tensao=%.1f calib=%.2f voltas=%.0f ruido=%.4f V\n",
    WiFi.status() == WL_CONNECTED ? "conectado" : "desconectado", ssid.c_str(),
    WiFi.localIP().toString().c_str(), servidor.c_str(), tensao, calib, voltas, zeroV);
}

void comando(String c) {
  c.trim();
  if (c.startsWith("WIFI:")) {
    String r = c.substring(5); int p = r.indexOf('|');
    ssid = p < 0 ? r : r.substring(0, p); senha = p < 0 ? "" : r.substring(p + 1);
    salvarTexto("ssid", ssid); salvarTexto("senha", senha);
    WiFi.disconnect(); conectarWifi(); Serial.println("OK WIFI");
  } else if (c.startsWith("SERVER:")) { servidor = c.substring(7); servidor.trim(); salvarTexto("url", servidor); Serial.println("OK SERVER"); }
  else if (c.startsWith("TOKEN:"))  { token = c.substring(6); token.trim(); salvarTexto("token", token); Serial.println("OK TOKEN"); }
  else if (c.startsWith("CALIB:"))  { calib = c.substring(6).toFloat(); salvarNum("calib", calib); Serial.println("OK CALIB"); }
  else if (c.startsWith("VOLTAS:")) { voltas = c.substring(7).toFloat(); if (voltas < 1) voltas = 1; salvarNum("voltas", voltas); Serial.println("OK VOLTAS"); }
  else if (c.startsWith("TENSAO:")) { tensao = c.substring(7).toFloat(); salvarNum("tensao", tensao); Serial.println("OK TENSAO"); }
  else if (c == "ZERO") {
    double s = 0; for (int i = 0; i < 5; i++) s += medirVrms();
    zeroV = s / 5; salvarNum("zero", zeroV);
    Serial.printf("OK ZERO ruido=%.4f V (%.3f A no circuito)\n", zeroV, zeroV * calib / voltas);
  }
  else if (c == "CLEAR") { prefs.begin("calcenergy", false); prefs.clear(); prefs.end(); ssid = senha = servidor = token = ""; zeroV = 0; WiFi.disconnect(); Serial.println("OK CLEAR"); }
  else if (c == "STATUS") status();
}

double medirVrms() {
  static int buf[AMOSTRAS_MAX];
  double offset = 0, soma = 0;
  int n = 0;
  unsigned long t0 = micros();
  while ((micros() - t0) < JANELA_US && n < AMOSTRAS_MAX) {
    buf[n] = analogRead(PINO_SENSOR); offset += buf[n]; n++;
    delayMicroseconds(600);
  }
  janelaRealUs = micros() - t0; nAmostras = n;
  offset /= n;
  for (int i = 0; i < n; i++) { double v = buf[i] - offset; soma += v * v; }
  return sqrt(soma / n) * 3.3 / 4095.0;
}

float lerCorrenteRMS() {
  double vRms = medirVrms();
  // Desconta o ruído de fundo (comando ZERO) em quadratura: ruído e sinal não se somam linearmente.
  double vLiq = vRms * vRms - (double)zeroV * zeroV;
  vLiq = vLiq > 0 ? sqrt(vLiq) : 0;
  double corrente = vLiq * calib / voltas;   // fio com N voltas no grampo multiplica a corrente por N
  // O limiar de ruído (0,05 A) é aplicado DEPOIS de dividir pelas voltas, isto é, sobre a corrente do circuito.
  return corrente < 0.05 ? 0 : (float)corrente;
}

void setup() {
  Serial.begin(115200);
  analogReadResolution(12);
  analogSetPinAttenuation(PINO_SENSOR, ADC_11db);
  carregar();
  conectarWifi();
  Serial.println("CalcEnergy pronto.");
}

void loop() {
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n') { comando(linha); linha = ""; } else if (ch != '\r') linha += ch;
  }
  if (ssid.length() == 0 || servidor.length() == 0) { delay(50); return; }
  if (WiFi.status() != WL_CONNECTED) {
    if (millis() - ultimaTentativaWifi > 15000) conectarWifi();
    delay(50); return;
  }
  if (millis() - ultimoEnvio < (unsigned long)(intervalo * 1000)) { delay(20); return; }
  ultimoEnvio = millis();

  float corrente = lerCorrenteRMS();
  float potencia = corrente * tensao;
  String corpo = "{\"potencia_watts\":" + String(potencia, 1) + ",\"intervalo_segundos\":" + String(intervalo, 0) + "}";
  HTTPClient http;
  http.begin(servidor + "/api/leitura");
  http.addHeader("Content-Type", "application/json");
  if (token.length() > 0) http.addHeader("X-Device-Token", token);
  int codigo = http.POST(corpo);
  Serial.printf("I=%.3f A  P=%.1f W  janela=%lu us  amostras=%d  -> HTTP %d\n", corrente, potencia, janelaRealUs, nAmostras, codigo);
  http.end();
}
