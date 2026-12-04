"""
ponte_serial_arduino.py
------------------------
Use este script SE você usar um Arduino Uno/Nano/Mega (sem WiFi) conectado
por cabo USB ao computador que roda o Flask. O Arduino deve enviar pela
Serial uma linha de texto JSON a cada leitura, por exemplo:

    {"dispositivo":"Geladeira","potencia_watts":243.5,"intervalo_segundos":5}

Este script lê a porta serial e repassa cada leitura para a API do
CalcEnergy via HTTP (/api/leitura), assim o Arduino não precisa saber
nada sobre HTTP/Flask.

Se você usar um ESP32/ESP8266 (que tem WiFi), NÃO precisa deste script:
grave o sketch de arduino/leitura_energia.ino, que já envia direto via WiFi.

Instalação:
    pip install pyserial requests

Uso:
    python ponte_serial_arduino.py --porta COM3          (Windows)
    python ponte_serial_arduino.py --porta /dev/ttyUSB0  (Linux)
    python ponte_serial_arduino.py --porta /dev/tty.usbserial-XXXX (macOS)
"""

import argparse
import json
import sys
import time

import requests

try:
    import serial
except ImportError:
    print("Este script precisa do pacote pyserial. Instale com: pip install pyserial")
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Ponte Serial Arduino -> CalcEnergy")
    parser.add_argument("--porta", required=True, help="Porta serial do Arduino, ex: COM3 ou /dev/ttyUSB0")
    parser.add_argument("--baud", type=int, default=9600, help="Baud rate (deve bater com o sketch .ino)")
    parser.add_argument("--url", default="http://localhost:5000", help="URL base do servidor Flask")
    args = parser.parse_args()

    print(f"Conectando na porta serial {args.porta} @ {args.baud} baud...")
    try:
        ser = serial.Serial(args.porta, args.baud, timeout=2)
    except serial.SerialException as e:
        print(f"Erro ao abrir porta serial: {e}")
        sys.exit(1)

    time.sleep(2)  # tempo para o Arduino reiniciar após abrir a porta
    print("Conectado. Aguardando leituras do Arduino... (Ctrl+C para parar)\n")

    try:
        while True:
            linha = ser.readline().decode("utf-8", errors="ignore").strip()
            if not linha:
                continue
            try:
                leitura = json.loads(linha)
            except json.JSONDecodeError:
                print(f"Linha ignorada (não é JSON válido): {linha}")
                continue

            try:
                resp = requests.post(f"{args.url}/api/leitura", json=leitura, timeout=5)
                if resp.ok:
                    print(f"OK: {leitura}")
                else:
                    print(f"Servidor recusou leitura ({resp.status_code}): {resp.text}")
            except requests.RequestException as e:
                print(f"Erro ao enviar para o servidor Flask: {e}")
    except KeyboardInterrupt:
        print("\nPonte serial encerrada.")
    finally:
        ser.close()


if __name__ == "__main__":
    main()
