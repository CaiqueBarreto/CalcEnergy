"""
potencia_dispositivos.py
--------------------------
Busca a potência típica (em Watts) de um eletrodoméstico, para preencher
automaticamente o campo "Potência" ao cadastrar um dispositivo — igual à
função "Pesquisar Consumo Automaticamente" do app desktop original.

Estratégia em duas camadas:
1. Dicionário local de valores típicos (rápido, sem depender de internet,
   cobre a grande maioria dos aparelhos residenciais).
2. Se não encontrar no dicionário, tenta uma busca online (DuckDuckGo HTML,
   sem precisar de chave de API) procurando um valor em Watts no texto dos
   resultados, como reforço para equipamentos fora do dicionário.

Os valores do dicionário são médias típicas de mercado — sempre vale
conferir a etiqueta/manual do aparelho real para um número exato.
"""

import re
import unicodedata

import requests
from bs4 import BeautifulSoup

# potência típica em Watts (valores médios de mercado)
DICIONARIO_POTENCIAS = {
    'geladeira': 250, 'refrigerador': 250, 'frigobar': 100, 'freezer': 300,
    'ar condicionado': 1200, 'ar-condicionado': 1200, 'split': 1200,
    'chuveiro': 5500, 'chuveiro eletrico': 5500, 'ducha': 5500,
    'micro-ondas': 1200, 'microondas': 1200, 'micro ondas': 1200,
    'tv': 100, 'televisao': 100, 'televisor': 100, 'smart tv': 120,
    'lampada led': 9, 'lampada incandescente': 60, 'lampada fluorescente': 15, 'lampada': 60,
    'ferro de passar': 1200, 'ferro eletrico': 1200,
    'maquina de lavar': 500, 'lavadora': 500, 'lava-loucas': 1200, 'lava loucas': 1200,
    'secadora de roupa': 2500, 'secadora': 2500,
    'secador de cabelo': 1800,
    'notebook': 65, 'laptop': 65, 'computador': 200, 'desktop': 200, 'pc': 200,
    'monitor': 30,
    'ventilador': 80, 'ventilador de teto': 100,
    'liquidificador': 300, 'batedeira': 300, 'processador de alimentos': 400,
    'cafeteira': 800, 'sanduicheira': 750, 'grill': 750,
    'torradeira': 800, 'chaleira eletrica': 1500,
    'aspirador de po': 1200, 'aspirador': 1200,
    'forno eletrico': 1500, 'forno de embutir': 2200,
    'fritadeira eletrica': 1500, 'air fryer': 1500, 'ar fritadeira': 1500,
    'roteador': 10, 'modem': 10, 'wifi': 10,
    'video game': 150, 'console': 150, 'playstation': 150, 'xbox': 150, 'nintendo switch': 40,
    'carregador de celular': 5, 'celular': 5,
    'exaustor': 150, 'coifa': 200,
    'bomba dagua': 750, 'bomba d\'agua': 750, 'motobomba': 750,
    'motor de portao': 200, 'portao eletronico': 200,
    'umidificador': 30, 'purificador de agua': 90, 'purificador de ar': 45,
    'panela eletrica': 700, 'panela de arroz': 700, 'panela de pressao eletrica': 900,
    'churrasqueira eletrica': 1600,
    'aquecedor': 1500, 'aquecedor eletrico': 1500,
    'ferro de solda': 60, 'furadeira': 500, 'serra eletrica': 1200,
}


def _normalizar(texto):
    """minúsculas, sem acento, sem espaços duplicados"""
    texto = texto.strip().lower()
    texto = unicodedata.normalize('NFKD', texto).encode('ascii', 'ignore').decode('ascii')
    return re.sub(r'\s+', ' ', texto)


def buscar_no_dicionario(nome_equipamento):
    """Tenta achar o equipamento no dicionário local, por correspondência
    exata ou por conter/estar contido em alguma chave conhecida."""
    alvo = _normalizar(nome_equipamento)
    if not alvo:
        return None

    if alvo in DICIONARIO_POTENCIAS:
        return DICIONARIO_POTENCIAS[alvo]

    # tenta achar a chave mais específica (mais longa) que bate por substring
    melhor_chave = None
    for chave in DICIONARIO_POTENCIAS:
        if chave in alvo or alvo in chave:
            if melhor_chave is None or len(chave) > len(melhor_chave):
                melhor_chave = chave

    return DICIONARIO_POTENCIAS[melhor_chave] if melhor_chave else None


def buscar_online(nome_equipamento, timeout=8):
    """Reforço: procura um valor em Watts no texto dos resultados de busca,
    para equipamentos que não estão no dicionário local. Não depende de
    chave de API, mas pode falhar se a busca bloquear o acesso — nesse caso
    retorna None e o usuário preenche manualmente."""
    query = f"{nome_equipamento} consumo potencia watts especificacao"
    cabecalhos = {
        'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                        '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
    }
    try:
        resp = requests.get(
            'https://html.duckduckgo.com/html/',
            params={'q': query}, headers=cabecalhos, timeout=timeout
        )
        resp.raise_for_status()
    except requests.RequestException:
        return None

    soup = BeautifulSoup(resp.text, 'html.parser')
    texto = soup.get_text(' ').lower()

    padrao = re.compile(r'(\d{1,5}(?:[.,]\d+)?)\s?(w|watts|kw)\b')
    valores = []
    for numero, unidade in padrao.findall(texto):
        try:
            valor = float(numero.replace(',', '.'))
        except ValueError:
            continue
        if unidade == 'kw':
            valor *= 1000
        if 1 <= valor <= 15000:  # descarta ruído (ex: "5G", códigos, anos)
            valores.append(valor)

    if not valores:
        return None

    valores.sort()
    meio = len(valores) // 2
    mediana = valores[meio] if len(valores) % 2 else (valores[meio - 1] + valores[meio]) / 2
    return round(mediana)


def pesquisar_potencia(nome_equipamento):
    """Ponto de entrada usado pela API. Retorna (potencia_watts, fonte) ou
    (None, None) se não encontrou de nenhuma forma."""
    valor = buscar_no_dicionario(nome_equipamento)
    if valor is not None:
        return valor, 'dicionario'

    valor = buscar_online(nome_equipamento)
    if valor is not None:
        return valor, 'busca-online'

    return None, None
