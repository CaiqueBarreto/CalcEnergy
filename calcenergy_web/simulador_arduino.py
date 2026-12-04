"""
simulador_arduino.py
---------------------
Simula um Arduino/ESP32 com um sensor de corrente (ex: ACS712) conectado a
um ou mais dispositivos elétricos. A cada poucos segundos, gera uma leitura
de potência instantânea (com uma variação aleatória realista em torno da
potência nominal do aparelho) e envia via HTTP POST para a API do CalcEnergy,
exatamente como uma placa real faria.

Use este script para demonstrar/testar o dashboard em tempo real sem precisar
de hardware. Quando o Arduino/ESP32 físico estiver pronto, basta gravar o
código de arduino/leitura_energia.ino nele — o formato dos dados enviados
é o mesmo.

Como usar:
    python simulador_arduino.py
    python simulador_arduino.py --url http://localhost:5000 --intervalo 5
    python simulador_arduino.py --dispositivos "Geladeira,TV,Ar-condicionado"
"""

import argparse
import random
import time
import sys
import requests


def obter_dispositivos(url):
    resp = requests.get(f"{url}/api/dispositivos", timeout=5)
    resp.raise_for_status()
    return resp.json()


def gerar_potencia_realista(potencia_nominal):
    """Simula flutuação natural de um equipamento real (ex: compressor da
    geladeira ligando/desligando, variação de rede, etc.)."""
    # 15% de chance do aparelho estar "em ciclo de descanso" (ex: geladeira)
    if random.random() < 0.15:
        return round(potencia_nominal * random.uniform(0.0, 0.05), 1)
    variacao = random.uniform(0.9, 1.08)
    return round(potencia_nominal * variacao, 1)


def enviar_leitura(url, dispositivo_id, potencia_watts, intervalo_segundos):
    payload = {
        "dispositivo_id": dispositivo_id,
        "potencia_watts": potencia_watts,
        "intervalo_segundos": intervalo_segundos,
    }
    r = requests.post(f"{url}/api/leitura", json=payload, timeout=5)
    r.raise_for_status()
    return r.json()


def main():
    parser = argparse.ArgumentParser(description="Simulador de Arduino/ESP32 para o CalcEnergy")
    parser.add_argument("--url", default="http://localhost:5000", help="URL base do servidor Flask")
    parser.add_argument("--intervalo", type=float, default=5.0, help="Segundos entre cada leitura")
    parser.add_argument("--dispositivos", default=None,
                         help="Lista de nomes separados por vírgula. Se omitido, simula todos.")
    args = parser.parse_args()

    try:
        dispositivos = obter_dispositivos(args.url)
    except requests.RequestException as e:
        print(f"Não foi possível conectar em {args.url}. O servidor Flask (app.py) está rodando? Erro: {e}")
        sys.exit(1)

    if args.dispositivos:
        nomes_filtrados = {n.strip() for n in args.dispositivos.split(",")}
        dispositivos = [d for d in dispositivos if d["nome"] in nomes_filtrados]

    if not dispositivos:
        print("Nenhum dispositivo encontrado para simular. Cadastre dispositivos na aba 'Dispositivos'.")
        sys.exit(1)

    print("Simulador de Arduino/ESP32 iniciado.")
    print(f"Servidor: {args.url}  |  Intervalo: {args.intervalo}s")
    print("Dispositivos simulados:", ", ".join(d["nome"] for d in dispositivos))
    print("Pressione Ctrl+C para parar.\n")

    try:
        while True:
            for d in dispositivos:
                potencia = gerar_potencia_realista(d["potencia_watts"])
                try:
                    resultado = enviar_leitura(args.url, d["id"], potencia, args.intervalo)
                    print(f"[{d['nome']}] {potencia:>7.1f} W  ->  "
                          f"+{resultado['consumo_kwh_intervalo']*1000:.3f} Wh neste intervalo")
                except requests.RequestException as e:
                    print(f"[{d['nome']}] Erro ao enviar leitura: {e}")
            time.sleep(args.intervalo)
    except KeyboardInterrupt:
        print("\nSimulador encerrado.")


if __name__ == "__main__":
    main()
