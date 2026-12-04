import os
from datetime import date, timedelta, datetime
import hmac
import threading
import calendar
from functools import wraps
import requests
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from database import DatabaseManager
from aneel_tarifa import buscar_tarifa_aneel, TarifaNaoEncontradaError, obter_amostra_bruta
from potencia_dispositivos import pesquisar_potencia
from io import BytesIO
from flask import send_file
import socket
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment

app = Flask(__name__)
app.secret_key = os.environ.get('CALCENERGY_SECRET_KEY', 'troque-esta-chave-antes-de-publicar-em-producao')
db = DatabaseManager()

DISTRIBUIDORA_PADRAO = 'COELBA'  # ajustável em /tarifa (admin) sem mexer no código


def mes_atual():
    return date.today().strftime('%Y-%m')


_busca_tarifa_lock = threading.Lock()
_busca_tarifa_em_andamento = False


def _buscar_tarifa_em_segundo_plano():
    """Consulta a ANEEL sem travar a página e grava a tarifa do mês."""
    global _busca_tarifa_em_andamento
    try:
        sigla = db.obter_config('distribuidora_sigla', DISTRIBUIDORA_PADRAO)
        r = buscar_tarifa_aneel(sigla)
        db.definir_tarifa(mes_atual(), r['tarifa_kwh'], r['distribuidora'], fonte='aneel-automatico')
    except Exception as e:  # sem rede, base fora do ar, nome não encontrado...
        print(f'[tarifa] consulta automática à ANEEL falhou: {e}')
    finally:
        db.fechar_conexao()
        _busca_tarifa_em_andamento = False


def tarifa_atual():
    """Tarifa (R$/kWh) vigente para o mês corrente, vinda do banco.
    Se ainda não há tarifa gravada, dispara a consulta à ANEEL em segundo
    plano (uma por vez) e, enquanto ela não termina, usa o valor de reserva."""
    global _busca_tarifa_em_andamento
    t = db.obter_tarifa_mes(mes_atual())
    if t['fonte'] == 'padrao':
        with _busca_tarifa_lock:
            if not _busca_tarifa_em_andamento:
                _busca_tarifa_em_andamento = True
                threading.Thread(target=_buscar_tarifa_em_segundo_plano, daemon=True).start()
    return t['tarifa_kwh']


def montar_resumo_relatorio(mes):
    """Monta o resumo do relatório para um mês ('AAAA-MM'): uma linha por dia
    (consumo, custo e economia) e o total do mês.

    Como a economia é calculada (e mostrada na tela):
      * dia: custo do dia anterior menos o custo do dia (positivo = gastou menos
        que no dia anterior; negativo = gastou mais). Sem registro no dia
        anterior, não há comparação.
      * mês: custo do mesmo período do mês anterior (dias 1..N) menos o custo do mês.
    """
    ano, mm = int(mes[:4]), int(mes[5:7])
    tarifa_mes = db.obter_tarifa_mes(mes)['tarifa_kwh']
    hoje = date.today()

    dias = []
    for r in db.obter_consumo_diario(mes):
        d = date.fromisoformat(r['data'])
        anterior = d - timedelta(days=1)
        kwh_ant = db.obter_consumo_do_dia(anterior.isoformat())
        custo = r['consumo_kwh'] * tarifa_mes
        item = {
            'data': r['data'],
            'horas': r['horas'],
            'consumo_kwh': r['consumo_kwh'],
            'custo': custo,
            'economia_rs': None,
            'economia_pct': None,
        }
        if kwh_ant is not None:
            tarifa_ant = db.obter_tarifa_mes(anterior.strftime('%Y-%m'))['tarifa_kwh']
            custo_ant = kwh_ant * tarifa_ant
            item['economia_rs'] = custo_ant - custo
            item['economia_pct'] = ((custo_ant - custo) / custo_ant * 100) if custo_ant > 0 else None
        dias.append(item)

    total_kwh = sum(d['consumo_kwh'] for d in dias)
    total_custo = total_kwh * tarifa_mes

    # período comparável: no mês corrente só até hoje; nos outros, o mês inteiro
    if (ano, mm) == (hoje.year, hoje.month):
        ate_dia = hoje.day
    else:
        ate_dia = calendar.monthrange(ano, mm)[1]
    mes_ant = (date(ano, mm, 1) - timedelta(days=1)).strftime('%Y-%m')
    ant_dias = db.obter_consumo_diario(mes_ant, ate_dia)
    comparacao = None
    if ant_dias:
        kwh_ant = sum(d['consumo_kwh'] for d in ant_dias)
        custo_ant = kwh_ant * db.obter_tarifa_mes(mes_ant)['tarifa_kwh']
        comparacao = {
            'mes_anterior': mes_ant,
            'ate_dia': ate_dia,
            'consumo_kwh': kwh_ant,
            'custo': custo_ant,
            'economia_rs': custo_ant - total_custo,
            'economia_pct': ((custo_ant - total_custo) / custo_ant * 100) if custo_ant > 0 else None,
        }

    return {
        'mes': mes,
        'tarifa_kwh': tarifa_mes,
        'dias': dias,
        'total': {'consumo_kwh': total_kwh, 'custo': total_custo, 'dias_com_registro': len(dias)},
        'comparacao_mes_anterior': comparacao,
    }


# ---------------------------------------------------------------------- #
# Autenticação
# ---------------------------------------------------------------------- #
def login_necessario(f):
    """Protege páginas HTML: redireciona para /login se não estiver logado."""
    @wraps(f)
    def decorada(*args, **kwargs):
        if 'usuario_id' not in session:
            return redirect(url_for('pagina_login'))
        return f(*args, **kwargs)
    return decorada


def login_necessario_api(f):
    """Protege endpoints JSON: devolve 401 se não estiver logado."""
    @wraps(f)
    def decorada(*args, **kwargs):
        if 'usuario_id' not in session:
            return jsonify({'erro': 'Não autenticado'}), 401
        return f(*args, **kwargs)
    return decorada


def admin_necessario(f):
    """Protege páginas HTML: exige estar logado E ser administrador."""
    @wraps(f)
    def decorada(*args, **kwargs):
        if 'usuario_id' not in session:
            return redirect(url_for('pagina_login'))
        if session.get('usuario_tipo') != 'admin':
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorada


def admin_necessario_api(f):
    """Protege endpoints JSON que só o administrador pode usar."""
    @wraps(f)
    def decorada(*args, **kwargs):
        if 'usuario_id' not in session:
            return jsonify({'erro': 'Não autenticado'}), 401
        if session.get('usuario_tipo') != 'admin':
            return jsonify({'erro': 'Apenas administradores podem fazer isso'}), 403
        return f(*args, **kwargs)
    return decorada


@app.route('/login', methods=['GET'])
def pagina_login():
    if 'usuario_id' in session:
        return redirect(url_for('index'))
    return render_template('login.html')


@app.route('/cadastro', methods=['GET'])
def pagina_cadastro():
    if 'usuario_id' in session:
        return redirect(url_for('index'))
    return render_template('cadastro.html')


@app.route('/api/login', methods=['POST'])
def api_login():
    dados = request.get_json(force=True)
    usuario = (dados.get('usuario') or '').strip()
    senha = dados.get('senha') or ''

    user = db.verificar_login(usuario, senha)
    if not user:
        return jsonify({'erro': 'Usuário ou senha inválidos'}), 401

    session['usuario_id'] = user['id']
    session['usuario_nome'] = user['nome']
    session['usuario_tipo'] = user['tipo']
    return jsonify({'ok': True})


@app.route('/api/cadastro', methods=['POST'])
def api_cadastro():
    """Cadastro público. Sempre cria um usuário comum (morador) —
    nunca aceita 'tipo' vindo do formulário, para que ninguém consiga
    se autopromover a administrador por aqui."""
    dados = request.get_json(force=True)
    usuario = (dados.get('usuario') or '').strip()
    senha = dados.get('senha') or ''
    nome = (dados.get('nome') or '').strip()

    if not usuario or not senha:
        return jsonify({'erro': 'Usuário e senha são obrigatórios'}), 400
    if len(senha) < 4:
        return jsonify({'erro': 'A senha precisa ter pelo menos 4 caracteres'}), 400

    novo_id = db.criar_usuario(usuario, senha, nome=nome, tipo='usuario')
    if novo_id is None:
        return jsonify({'erro': f"O usuário '{usuario}' já existe"}), 409

    return jsonify({'ok': True}), 201


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('pagina_login'))


# ---------------------------------------------------------------------- #
# Páginas
# ---------------------------------------------------------------------- #
@app.route('/')
@login_necessario
def index():
    return render_template('index.html', tarifa=tarifa_atual())


@app.route('/dispositivos')
@login_necessario
def pagina_dispositivos():
    return render_template('dispositivos.html')


@app.route('/monitorar')
@login_necessario
def pagina_monitorar():
    return render_template('monitorar.html')


@app.route('/relatorio')
@login_necessario
def pagina_relatorio():
    return render_template('relatorio.html', tarifa=tarifa_atual())


@app.route('/usuarios')
@admin_necessario
def pagina_usuarios():
    return render_template('usuarios.html')


@app.route('/tarifa')
@admin_necessario
def pagina_tarifa():
    return render_template('tarifa.html')


# ---------------------------------------------------------------------- #
# API - Dispositivos
# GET /api/dispositivos fica público de propósito: é usado pelo
# simulador/Arduino para descobrir os IDs dos dispositivos, e essas
# ferramentas não têm como fazer login via sessão de navegador.
# ---------------------------------------------------------------------- #
@app.route('/api/dispositivos', methods=['GET'])
def api_listar_dispositivos():
    return jsonify(db.obter_dispositivos())


@app.route('/api/dispositivos', methods=['POST'])
@login_necessario_api
def api_adicionar_dispositivo():
    dados = request.get_json(force=True)
    nome = (dados.get('nome') or '').strip()
    try:
        potencia = float(dados.get('potencia_watts'))
    except (TypeError, ValueError):
        return jsonify({'erro': 'Potência inválida'}), 400

    if not nome:
        return jsonify({'erro': 'Nome é obrigatório'}), 400

    novo_id = db.adicionar_dispositivo(nome, potencia)
    if novo_id is None:
        return jsonify({'erro': f"Dispositivo '{nome}' já existe"}), 409
    return jsonify({'id': novo_id, 'nome': nome, 'potencia_watts': potencia}), 201


@app.route('/api/dispositivos/<int:dispositivo_id>', methods=['DELETE'])
@login_necessario_api
def api_remover_dispositivo(dispositivo_id):
    ok = db.remover_dispositivo(dispositivo_id)
    if not ok:
        return jsonify({'erro': 'Dispositivo não encontrado'}), 404
    return jsonify({'ok': True})


@app.route('/api/dispositivos/<int:dispositivo_id>/arduino', methods=['POST'])
@login_necessario_api
def api_definir_arduino(dispositivo_id):
    dados = request.get_json(force=True)
    ativo = bool(dados.get('ativo'))
    db.definir_monitorado_arduino(dispositivo_id, ativo)
    return jsonify({'ok': True})


@app.route('/api/pesquisar-potencia', methods=['GET'])
@login_necessario_api
def api_pesquisar_potencia():
    nome = (request.args.get('nome') or '').strip()
    if not nome:
        return jsonify({'erro': 'Informe o nome do equipamento'}), 400

    potencia, fonte = pesquisar_potencia(nome)
    if potencia is None:
        return jsonify({'erro': 'Não encontrei a potência automaticamente para esse equipamento'}), 404

    return jsonify({'potencia_watts': potencia, 'fonte': fonte})


# ---------------------------------------------------------------------- #
# API - Consumo manual (equivalente à tela "Monitorar Dispositivos")
# ---------------------------------------------------------------------- #
@app.route('/api/consumo', methods=['POST'])
@login_necessario_api
def api_registrar_consumo_manual():
    dados = request.get_json(force=True)
    try:
        dispositivo_id = int(dados.get('dispositivo_id'))
        tempo_ligado = float(dados.get('tempo_ligado'))
    except (TypeError, ValueError):
        return jsonify({'erro': 'Dados inválidos'}), 400

    consumo = db.registrar_consumo_manual(dispositivo_id, tempo_ligado)
    if consumo is None:
        return jsonify({'erro': 'Dispositivo não encontrado'}), 404
    tarifa = tarifa_atual()
    return jsonify({'consumo_kwh': consumo, 'custo': consumo * tarifa})


# ---------------------------------------------------------------------- #
# API - Leitura do Arduino / simulador (tempo real)
# ---------------------------------------------------------------------- #
@app.route('/api/leitura', methods=['POST'])
def api_receber_leitura_arduino():
    """Endpoint chamado pelo Arduino/ESP32 real OU pelo simulador
    (simulador_arduino.py). Espera JSON:
    {
        "dispositivo": "Geladeira",       # nome OU
        "dispositivo_id": 1,               # id (um dos dois)
        "potencia_watts": 243.7,           # potência instantânea medida
        "intervalo_segundos": 5            # há quanto tempo desde a última leitura
    }
    """
    if db.obter_config('exigir_token_esp32', '1') == '1':
        enviado = request.headers.get('X-Device-Token', '')
        if not hmac.compare_digest(enviado, db.obter_token_esp32()):
            return jsonify({'erro': 'Token do dispositivo inválido ou ausente'}), 401

    db.definir_config('esp32_ultimo_contato', datetime.now().isoformat(timespec='seconds'))
    db.definir_config('esp32_ultimo_ip', request.remote_addr or '')

    dados = request.get_json(force=True)

    dispositivo_id = dados.get('dispositivo_id')
    if dispositivo_id is None and dados.get('dispositivo'):
        disp = db.obter_dispositivo_por_nome(dados['dispositivo'])
        dispositivo_id = disp['id'] if disp else None

    # Sem nome/id (ESP32 real): usa o dispositivo com o botão
    # "Vinculado ao Arduino" ligado no site.
    if dispositivo_id is None and not dados.get('dispositivo'):
        vinculados = db.obter_dispositivos_vinculados()
        if len(vinculados) == 0:
            return jsonify({'erro': 'Nenhum dispositivo está vinculado ao Arduino. '
                                    'Ligue o botão "Vinculado ao Arduino" de um dispositivo no site.'}), 409
        if len(vinculados) > 1:
            nomes = ', '.join(d['nome'] for d in vinculados)
            return jsonify({'erro': f'Mais de um dispositivo vinculado ({nomes}). '
                                    'Deixe apenas um ligado.'}), 409
        dispositivo_id = vinculados[0]['id']

    if dispositivo_id is None:
        return jsonify({'erro': 'Dispositivo informado não existe'}), 404

    try:
        potencia_watts = float(dados.get('potencia_watts'))
        intervalo_segundos = float(dados.get('intervalo_segundos', 5))
    except (TypeError, ValueError):
        return jsonify({'erro': 'potencia_watts inválida'}), 400

    consumo = db.registrar_leitura_arduino(dispositivo_id, potencia_watts, intervalo_segundos)
    if consumo is None:
        return jsonify({'erro': 'Dispositivo não encontrado'}), 404

    disp = db.obter_dispositivo(dispositivo_id)
    return jsonify({'ok': True, 'dispositivo': disp['nome'], 'consumo_kwh_intervalo': consumo})


# ---------------------------------------------------------------------- #
# Configuração do ESP32 pelo site (somente admin)
# ---------------------------------------------------------------------- #
def _ip_da_rede():
    """IP deste computador na rede local (o que o ESP32 usa para chegar aqui)."""
    try:
        sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sk.connect(('8.8.8.8', 80))
        ip = sk.getsockname()[0]
        sk.close()
        return ip
    except OSError:
        return '127.0.0.1'


def _dados_esp32():
    ultimo = db.obter_config('esp32_ultimo_contato')
    online = False
    if ultimo:
        try:
            online = (datetime.now() - datetime.fromisoformat(ultimo)).total_seconds() < 30
        except ValueError:
            pass
    return {
        'token': db.obter_token_esp32(),
        'exigir_token': db.obter_config('exigir_token_esp32', '1') == '1',
        'url_servidor': f"http://{_ip_da_rede()}:{request.host.split(':')[1] if ':' in request.host else 80}",
        'ultimo_contato': ultimo,
        'ultimo_ip': db.obter_config('esp32_ultimo_ip'),
        'online': online,
    }


@app.route('/api/esp32/config', methods=['GET'])
@admin_necessario_api
def api_esp32_config():
    return jsonify(_dados_esp32())


@app.route('/api/esp32/config', methods=['POST'])
@admin_necessario_api
def api_esp32_config_salvar():
    dados = request.get_json(silent=True) or {}
    if 'exigir_token' in dados:
        db.definir_config('exigir_token_esp32', '1' if dados['exigir_token'] else '0')
    if dados.get('regenerar'):
        db.regenerar_token_esp32()
    return jsonify(_dados_esp32())


@app.route('/api/esp32/firmware.ino', methods=['GET'])
@admin_necessario_api
def api_esp32_firmware():
    caminho = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           'arduino', 'calcenergy_esp32', 'calcenergy_esp32.ino')
    with open(caminho, encoding='utf-8') as f:
        codigo = f.read()
    url = (request.args.get('url') or request.host_url).rstrip('/')
    codigo = codigo.replace('__SERVER_URL__', url).replace('__TOKEN__', db.obter_token_esp32())
    return send_file(BytesIO(codigo.encode('utf-8')), mimetype='text/plain',
                     as_attachment=True, download_name='calcenergy_esp32.ino')


@app.route('/api/ultimas-leituras', methods=['GET'])
@login_necessario_api
def api_ultimas_leituras():
    """Usado pelo dashboard (polling a cada poucos segundos) para simular
    monitoramento em tempo real."""
    leituras = db.ultimas_leituras()
    tarifa = tarifa_atual()
    resumo = db.obter_resumo_hoje(tarifa)
    potencia_instantanea_total = sum(
        (d['potencia_atual'] or 0) for d in leituras if d['monitorado_arduino']
    )
    return jsonify({
        'dispositivos': leituras,
        'resumo_hoje': resumo,
        'potencia_instantanea_total_w': potencia_instantanea_total,
        'tarifa_kwh': tarifa,
    })


# ---------------------------------------------------------------------- #
# API - Gestão de usuários (somente administradores)
# ---------------------------------------------------------------------- #
@app.route('/api/usuarios', methods=['GET'])
@admin_necessario_api
def api_listar_usuarios():
    return jsonify(db.obter_usuarios())


@app.route('/api/usuarios', methods=['POST'])
@admin_necessario_api
def api_criar_usuario():
    dados = request.get_json(force=True)
    usuario = (dados.get('usuario') or '').strip()
    senha = dados.get('senha') or ''
    nome = (dados.get('nome') or '').strip()
    tipo = dados.get('tipo') or 'usuario'

    if not usuario or not senha:
        return jsonify({'erro': 'Usuário e senha são obrigatórios'}), 400
    if tipo not in ('usuario', 'admin'):
        return jsonify({'erro': 'Tipo inválido'}), 400

    novo_id = db.criar_usuario(usuario, senha, nome=nome, tipo=tipo)
    if novo_id is None:
        return jsonify({'erro': f"O usuário '{usuario}' já existe"}), 409
    return jsonify({'id': novo_id, 'usuario': usuario, 'tipo': tipo}), 201


@app.route('/api/usuarios/<int:usuario_id>', methods=['DELETE'])
@admin_necessario_api
def api_remover_usuario(usuario_id):
    alvo = db.obter_usuario_por_id(usuario_id)
    if not alvo:
        return jsonify({'erro': 'Usuário não encontrado'}), 404

    if usuario_id == session.get('usuario_id'):
        return jsonify({'erro': 'Você não pode remover seu próprio usuário'}), 400

    if alvo['tipo'] == 'admin' and db.contar_admins() <= 1:
        return jsonify({'erro': 'Precisa existir pelo menos um administrador'}), 400

    db.remover_usuario(usuario_id)
    return jsonify({'ok': True})


# ---------------------------------------------------------------------- #
# API - Tarifa (busca automática na ANEEL + histórico mensal)
# ---------------------------------------------------------------------- #
@app.route('/api/tarifa', methods=['GET'])
@login_necessario_api
def api_tarifa_atual():
    atual = db.obter_tarifa_mes(mes_atual())
    return jsonify({
        'atual': atual,
        'distribuidora_configurada': db.obter_config('distribuidora_sigla', DISTRIBUIDORA_PADRAO),
        'historico': db.obter_historico_tarifas(),
    })


@app.route('/api/tarifa/configuracao', methods=['POST'])
@admin_necessario_api
def api_tarifa_configuracao():
    dados = request.get_json(force=True)
    sigla = (dados.get('distribuidora') or '').strip()
    if not sigla:
        return jsonify({'erro': 'Informe a sigla/nome da distribuidora'}), 400
    db.definir_config('distribuidora_sigla', sigla)
    return jsonify({'ok': True, 'distribuidora_configurada': sigla})


@app.route('/api/tarifa/buscar', methods=['POST'])
@admin_necessario_api
def api_tarifa_buscar():
    """Busca a tarifa oficial mais recente na base de Dados Abertos da ANEEL
    para a distribuidora configurada, e grava como a tarifa do mês atual."""
    dados = request.get_json(silent=True) or {}
    sigla = (dados.get('distribuidora') or
             db.obter_config('distribuidora_sigla', DISTRIBUIDORA_PADRAO))

    try:
        resultado = buscar_tarifa_aneel(sigla)
    except TarifaNaoEncontradaError as e:
        return jsonify({'erro': str(e)}), 404
    except requests.RequestException as e:
        return jsonify({'erro': f'Não foi possível acessar a base da ANEEL agora: {e}'}), 502

    db.definir_tarifa(
        mes_atual(),
        resultado['tarifa_kwh'],
        resultado['distribuidora'],
        fonte='aneel-automatico'
    )
    db.definir_config('distribuidora_sigla', sigla)

    return jsonify({'ok': True, 'resultado': resultado})


@app.route('/api/tarifa/debug-colunas', methods=['POST'])
@admin_necessario_api
def api_tarifa_debug_colunas():
    """Ferramenta de diagnóstico: mostra os nomes reais das colunas do CSV
    da ANEEL e uma linha de exemplo, pra descobrir por que a busca normal
    não está batendo com os filtros esperados."""
    dados = request.get_json(silent=True) or {}
    sigla = (dados.get('distribuidora') or
             db.obter_config('distribuidora_sigla', DISTRIBUIDORA_PADRAO))
    try:
        resultado = obter_amostra_bruta(sigla)
    except requests.RequestException as e:
        return jsonify({'erro': f'Não foi possível acessar a base da ANEEL agora: {e}'}), 502
    return jsonify(resultado)


@app.route('/api/tarifa/manual', methods=['POST'])
@admin_necessario_api
def api_tarifa_manual():
    """Permite ao admin definir a tarifa do mês manualmente — útil quando a
    busca automática falha (ex: nome da distribuidora não bate) ou quando o
    admin já sabe o valor exato que veio na conta de luz."""
    dados = request.get_json(force=True)
    try:
        tarifa_kwh = float(dados.get('tarifa_kwh'))
    except (TypeError, ValueError):
        return jsonify({'erro': 'Tarifa inválida'}), 400
    if tarifa_kwh <= 0:
        return jsonify({'erro': 'Tarifa precisa ser maior que zero'}), 400

    mes = (dados.get('mes_referencia') or mes_atual()).strip()
    distribuidora = (dados.get('distribuidora') or
                      db.obter_config('distribuidora_sigla', DISTRIBUIDORA_PADRAO))

    db.definir_tarifa(mes, tarifa_kwh, distribuidora, fonte='manual')
    return jsonify({'ok': True})


# ---------------------------------------------------------------------- #
# API - Relatório
# ---------------------------------------------------------------------- #
@app.route('/api/relatorio', methods=['GET'])
@login_necessario_api
def api_relatorio():
    dados = db.obter_relatorio_agrupado()
    return jsonify(dados)


@app.route('/api/relatorio/resumo', methods=['GET'])
@login_necessario_api
def api_relatorio_resumo():
    """Tabela do relatório: dia a dia + total do mês (custo e economia)."""
    meses = db.obter_meses_com_dados()
    mes = request.args.get('mes') or (meses[0] if meses else mes_atual())
    valido = len(mes) == 7 and mes[4] == '-' and (mes[:4] + mes[5:]).isdigit() and 1 <= int(mes[5:]) <= 12
    if not valido:
        return jsonify({'erro': 'Mês inválido (use AAAA-MM)'}), 400
    resumo = montar_resumo_relatorio(mes)
    resumo['meses_disponiveis'] = meses or [mes]
    return jsonify(resumo)


@app.route('/api/relatorio/<data>/<int:dispositivo_id>', methods=['DELETE'])
@login_necessario_api
def api_deletar_registro(data, dispositivo_id):
    ok = db.deletar_registro_do_dia(data, dispositivo_id)
    return jsonify({'ok': ok})
@app.route('/relatorio/exportar-excel')
@login_necessario
def exportar_relatorio_excel():
    """Gera e devolve um arquivo .xlsx com o relatório completo de consumo."""
    dados = db.obter_relatorio_agrupado()
    tarifa = tarifa_atual()

    wb = Workbook()
    ws = wb.active
    ws.title = 'Relatório CalcEnergy'

    cabecalho = ['Data', 'Dispositivo', 'Tempo (h)', 'Consumo (kWh)', 'Custo (R$)', 'Origem']
    ws.append(cabecalho)
    for celula in ws[1]:
        celula.font = Font(bold=True, color='04210F')
        celula.fill = PatternFill(start_color='3DDC84', end_color='3DDC84', fill_type='solid')
        celula.alignment = Alignment(horizontal='center')

    consumo_total = 0.0
    custo_total = 0.0
    for r in sorted(dados, key=lambda x: x['data'], reverse=True):
        custo = r['consumo_total'] * tarifa
        origem = 'Arduino' if r['origem'] == 'arduino' else 'Manual'
        ws.append([
            r['data'], r['nome'],
            round(r['tempo_total'], 2), round(r['consumo_total'], 3),
            round(custo, 2), origem
        ])
        consumo_total += r['consumo_total']
        custo_total += custo

    ws.append([])
    ws.append(['', '', '', 'TOTAL CONSUMO (kWh):', round(consumo_total, 3), ''])
    ws.append(['', '', '', 'TOTAL CUSTO (R$):', round(custo_total, 2), ''])

    for coluna in ws.columns:
        maior = max((len(str(c.value)) for c in coluna if c.value is not None), default=8)
        ws.column_dimensions[coluna[0].column_letter].width = maior + 3


    # ---- aba com o resumo por dia e total do mês (custo e economia) ----
    ws2 = wb.create_sheet('Resumo diário')
    ws2.append(['Data', 'Consumo (kWh)', 'Custo (R$)', 'Economia vs. dia anterior (R$)', 'Economia (%)'])
    for celula in ws2[1]:
        celula.font = Font(bold=True, color='04210F')
        celula.fill = PatternFill(start_color='3DDC84', end_color='3DDC84', fill_type='solid')
        celula.alignment = Alignment(horizontal='center')
    for mes in db.obter_meses_com_dados():
        resumo = montar_resumo_relatorio(mes)
        for d in reversed(resumo['dias']):
            ws2.append([
                d['data'], round(d['consumo_kwh'], 3), round(d['custo'], 2),
                None if d['economia_rs'] is None else round(d['economia_rs'], 2),
                None if d['economia_pct'] is None else round(d['economia_pct'], 1),
            ])
        comp = resumo['comparacao_mes_anterior']
        ws2.append([
            f"TOTAL {mes}", round(resumo['total']['consumo_kwh'], 3), round(resumo['total']['custo'], 2),
            None if not comp else round(comp['economia_rs'], 2),
            None if not comp or comp['economia_pct'] is None else round(comp['economia_pct'], 1),
        ])
        for celula in ws2[ws2.max_row]:
            celula.font = Font(bold=True)
        ws2.append([])
    for coluna in ws2.columns:
        maior = max((len(str(c.value)) for c in coluna if c.value is not None), default=8)
        ws2.column_dimensions[coluna[0].column_letter].width = maior + 3

    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    nome_arquivo = f"relatorio_calcenergy_{date.today().isoformat()}.xlsx"
    return send_file(
        buffer,
        as_attachment=True,
        download_name=nome_arquivo,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

if __name__ == '__main__':
    # host 0.0.0.0 para permitir que o Arduino/ESP32 na mesma rede local
    # consiga enviar requisições HTTP para este servidor.
    app.run(host='0.0.0.0', port=5000, debug=True)
