"""
aneel_tarifa.py
-----------------
Busca a tarifa de energia elétrica residencial (R$/kWh) vigente para uma
distribuidora, direto na base de Dados Abertos da ANEEL (Agência Nacional
de Energia Elétrica) — fonte pública, oficial e gratuita, sem precisar de
chave de API.

Dataset usado (atualizado mensalmente pela própria ANEEL):
https://dadosabertos.aneel.gov.br/dataset/tarifas-distribuidoras-energia-eletrica

O valor final é: Tarifa de Energia (TE) + Tarifa de Uso do Sistema de
Distribuição (TUSD), ambas em R$/MWh na base de dados, convertidas para
R$/kWh (dividindo por 1000). Esse é o valor de "Tarifa de Aplicação"
homologado, para o subgrupo B1 (baixa tensão), classe Residencial,
modalidade Convencional — ou seja, a tarifa "padrão" que aparece na conta
de luz da maioria das residências (sem contar bandeira tarifária e impostos
como ICMS, que variam por estado/mês e não constam nesse dataset).

Este módulo não depende de nenhuma biblioteca fora do requirements.txt do
projeto (só usa `requests`, que já está instalado).
"""

import csv
import io
from datetime import date

import requests

URL_CSV_TARIFAS = (
    "https://dadosabertos.aneel.gov.br/dataset/5a583f3e-1646-4f67-bf0f-69db4203e89e/"
    "resource/fcf2906c-7c32-4b9b-a637-054e7a5234f4/download/"
    "tarifas-homologadas-distribuidoras-energia-eletrica.csv"
)


class TarifaNaoEncontradaError(Exception):
    pass


def _abrir_csv_remoto(timeout=60):
    """Baixa o CSV da ANEEL em streaming (arquivo é grande, ~dezenas de MB)
    e devolve um csv.DictReader pronto pra iterar linha a linha, sem
    carregar o arquivo inteiro na memória de uma vez."""
    cabecalhos = {
        # a ANEEL bloqueia requisições sem um User-Agent de navegador (403)
        'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                        '(KHTML, like Gecko) Chrome/124.0 Safari/537.36'),
        'Accept': 'text/csv,application/octet-stream,*/*',
    }
    resposta = requests.get(URL_CSV_TARIFAS, stream=True, timeout=timeout, headers=cabecalhos)
    resposta.raise_for_status()

    # Arquivos da ANEEL costumam vir em latin-1/cp1252 e separados por ';'
    resposta.encoding = 'utf-8'
    linhas = resposta.iter_lines(decode_unicode=True)

    primeira_linha = next(linhas)
    delimitador = ';' if primeira_linha.count(';') > primeira_linha.count(',') else ','

    def gerador_linhas():
        yield primeira_linha
        for linha in linhas:
            if linha:
                yield linha

    return csv.DictReader(gerador_linhas(), delimiter=delimitador)


def buscar_tarifa_aneel(sigla_distribuidora, subgrupo='B1', classe='Residencial',
                          modalidade='Convencional', subclasse='Residencial'):
    """Procura, na base da ANEEL, a tarifa de aplicação vigente mais recente
    para a distribuidora informada.

    sigla_distribuidora: parte do nome/sigla da distribuidora, ex: 'COELBA'
    (padrão deste projeto, Neoenergia Bahia), 'CEMIG', 'LIGHT'. A busca é por
    'contém', sem diferenciar maiúsculas/minúsculas, então não precisa ser exato.

    Retorna um dicionário com tarifa_kwh, te, tusd, vigencia_inicio,
    distribuidora (nome completo encontrado) e fonte.
    Levanta TarifaNaoEncontradaError se nada bater com os filtros.
    """
    alvo = sigla_distribuidora.strip().upper()
    hoje = date.today().isoformat()

    candidatos_agente = []  # linhas cujo SigAgente contém o alvo, sem aplicar os outros filtros
    melhor_linha = None
    melhor_vigencia = None
    total_linhas = 0

    leitor = _abrir_csv_remoto()

    for linha in leitor:
        total_linhas += 1
        linha = {(k or '').strip(): (v or '').strip() for k, v in linha.items()}

        sig_agente = linha.get('SigAgente', '').upper()
        if alvo not in sig_agente:
            continue

        candidatos_agente.append(linha)

        if 'aplic' not in linha.get('DscBaseTarifaria', '').strip().lower():
            continue
        if linha.get('DscSubGrupo', '').strip().upper() != subgrupo.upper():
            continue
        if classe and linha.get('DscClasse', '').strip().lower() != classe.lower():
            continue
        if modalidade and linha.get('DscModalidadeTarifaria', '').strip().lower() != modalidade.lower():
            continue
        # B1 também tem subclasses (Baixa Renda, Rural, Serviço Público de Irrigação...)
        # com tarifas diferentes; só a subclasse "Residencial" é a tarifa comum de uma casa.
        if subclasse and 'DscSubClasse' in linha and linha.get('DscSubClasse', '').strip().lower() != subclasse.lower():
            continue

        vigencia_inicio = linha.get('DatInicioVigencia', '')
        if vigencia_inicio and vigencia_inicio > hoje:
            continue
        if not vigencia_inicio:
            continue

        if melhor_vigencia is None or vigencia_inicio > melhor_vigencia:
            melhor_vigencia = vigencia_inicio
            melhor_linha = linha

    if melhor_linha is None:
        if not candidatos_agente:
            raise TarifaNaoEncontradaError(
                f"Nenhuma distribuidora com sigla contendo '{sigla_distribuidora}' foi encontrada "
                f"na base da ANEEL (foram analisadas {total_linhas} linhas do arquivo). O nome usado "
                "pela ANEEL pode ser diferente do nome popular — confira em "
                "https://dadosabertos.aneel.gov.br qual é a sigla exata (campo SigAgente)."
            )
        amostras = set()
        for c in candidatos_agente[:300]:
            amostras.add((
                c.get('DscSubGrupo', ''), c.get('DscClasse', ''),
                c.get('DscModalidadeTarifaria', ''), c.get('DscBaseTarifaria', '')
            ))
        amostra_txt = ' | '.join(
            f"subgrupo={a[0]}, classe={a[1]}, modalidade={a[2]}, base={a[3]}"
            for a in list(amostras)[:6]
        )
        raise TarifaNaoEncontradaError(
            f"Encontrei {len(candidatos_agente)} linha(s) de '{sigla_distribuidora}' na base da ANEEL, "
            f"mas nenhuma bateu com os filtros esperados (subgrupo={subgrupo}, classe={classe}, "
            f"modalidade={modalidade}, base=Tarifa de Aplicação). Combinações que existem para essa "
            f"distribuidora: {amostra_txt}"
        )

    def _para_float(valor_str):
        if not valor_str:
            return 0.0
        return float(valor_str.replace('.', '').replace(',', '.')) if ',' in valor_str else float(valor_str)

    vlr_te = _para_float(melhor_linha.get('VlrTE', '0'))
    vlr_tusd = _para_float(melhor_linha.get('VlrTUSD', '0'))

    tarifa_r_por_mwh = vlr_te + vlr_tusd
    tarifa_kwh = round(tarifa_r_por_mwh / 1000, 6)

    return {
        'tarifa_kwh': tarifa_kwh,
        'te_r_mwh': vlr_te,
        'tusd_r_mwh': vlr_tusd,
        'vigencia_inicio': melhor_vigencia,
        'distribuidora': melhor_linha.get('SigAgente', sigla_distribuidora),
        'resolucao': melhor_linha.get('DscREH', ''),
        'subgrupo': melhor_linha.get('DscSubGrupo', subgrupo),
        'classe': melhor_linha.get('DscClasse', classe),
        'subclasse': melhor_linha.get('DscSubClasse', ''),
        'modalidade': melhor_linha.get('DscModalidadeTarifaria', modalidade),
        'consultado_em': date.today().isoformat(),
        'fonte': 'aneel-automatico',
    }


def obter_amostra_bruta(sigla_distribuidora, limite=1):
    """Ferramenta de diagnóstico: devolve os nomes EXATOS das colunas do CSV
    e algumas linhas cruas (sem nenhum filtro) para a distribuidora
    informada. Usado para descobrir o nome certo de uma coluna quando a
    busca normal não encontra nada."""
    alvo = sigla_distribuidora.strip().upper()
    leitor = _abrir_csv_remoto()
    fieldnames = leitor.fieldnames

    amostras = []
    for linha in leitor:
        sig_agente = (linha.get('SigAgente') or '').strip().upper()
        if alvo in sig_agente:
            amostras.append({(k or '').strip(): (v or '').strip() for k, v in linha.items()})
            if len(amostras) >= limite:
                break

    return {'colunas': fieldnames, 'amostras': amostras}
