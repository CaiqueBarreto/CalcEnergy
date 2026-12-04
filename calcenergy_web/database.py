import sqlite3
import os
import secrets
import threading
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'calcenergy.db')


class DatabaseManager:
    """Gerencia toda a persistência do CalcEnergy (dispositivos, leituras manuais
    e leituras vindas do Arduino / simulador)."""

    def __init__(self, db_name=DB_PATH):
        # Uma conexão/cursor POR THREAD: o Flask atende várias requisições ao mesmo
        # tempo (ESP32 enviando + navegador consultando) e um cursor compartilhado
        # causava "Recursive use of cursors not allowed".
        self._db_name = db_name
        self._local = threading.local()
        self._criar_tabelas()
        self._migrar_schema()
        self._seed_inicial()
        self._seed_admin()

    @property
    def conn(self):
        c = getattr(self._local, 'conn', None)
        if c is None:
            c = sqlite3.connect(self._db_name, timeout=15)
            c.row_factory = sqlite3.Row
            self._local.conn = c
            self._local.cursor = c.cursor()
        return c

    @property
    def cursor(self):
        self.conn  # garante criação da conexão desta thread
        return self._local.cursor

    # ------------------------------------------------------------------ #
    # Estrutura
    # ------------------------------------------------------------------ #
    def _criar_tabelas(self):
        self.cursor.execute('''
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario TEXT NOT NULL UNIQUE,
            senha_hash TEXT NOT NULL,
            nome TEXT,
            tipo TEXT NOT NULL DEFAULT 'usuario',
            criado_em DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        ''')
        self.cursor.execute('''
        CREATE TABLE IF NOT EXISTS dispositivos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL UNIQUE,
            potencia_watts REAL NOT NULL,
            potencia_atual REAL DEFAULT 0,
            monitorado_arduino INTEGER DEFAULT 0,
            ultima_leitura DATETIME
        )
        ''')
        self.cursor.execute('''
        CREATE TABLE IF NOT EXISTS registros_consumo (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            data DATE NOT NULL,
            hora TIME NOT NULL,
            dispositivo_id INTEGER NOT NULL,
            tempo_ligado REAL NOT NULL,
            consumo_kwh REAL NOT NULL,
            origem TEXT DEFAULT 'manual',
            FOREIGN KEY (dispositivo_id) REFERENCES dispositivos(id)
        )
        ''')
        self.cursor.execute('''
        CREATE TABLE IF NOT EXISTS tarifas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mes_referencia TEXT NOT NULL UNIQUE,
            distribuidora TEXT NOT NULL,
            tarifa_kwh REAL NOT NULL,
            fonte TEXT DEFAULT 'manual',
            atualizado_em DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        ''')
        self.cursor.execute('''
        CREATE TABLE IF NOT EXISTS configuracoes (
            chave TEXT PRIMARY KEY,
            valor TEXT
        )
        ''')
        self.conn.commit()

    def _migrar_schema(self):
        """Garante compatibilidade com bancos criados antes da coluna 'tipo' existir."""
        self.cursor.execute("PRAGMA table_info(usuarios)")
        colunas = {row['name'] for row in self.cursor.fetchall()}
        if 'tipo' not in colunas:
            self.cursor.execute("ALTER TABLE usuarios ADD COLUMN tipo TEXT NOT NULL DEFAULT 'usuario'")
            # quem já existia antes do sistema de papéis vira admin (comportamento anterior)
            self.cursor.execute("UPDATE usuarios SET tipo = 'admin' WHERE usuario = 'admin'")
            self.conn.commit()

    def _seed_inicial(self):
        if not self.obter_dispositivos():
            padrao = [
                ("Geladeira", 250.0),
                ("Lampada da Sala", 60.0),
                ("Lampada da Cozinha", 60.0),
                ("Lampada do Banheiro", 60.0),
                ("Chuveiro do Banheiro", 2100.0),
                ("Ar-condicionado", 2000.0),
                ("TV", 100.0),
            ]
            for nome, potencia in padrao:
                self.adicionar_dispositivo(nome, potencia)

    def _seed_admin(self):
        """Cria o usuário administrador padrão na primeira execução."""
        if not self.obter_usuario('admin'):
            self.criar_usuario('admin', '123456', nome='Administrador', tipo='admin')

    # ------------------------------------------------------------------ #
    # Usuários / autenticação
    # ------------------------------------------------------------------ #
    def criar_usuario(self, usuario, senha, nome=None, tipo='usuario'):
        if tipo not in ('usuario', 'admin'):
            tipo = 'usuario'
        try:
            self.cursor.execute(
                "INSERT INTO usuarios (usuario, senha_hash, nome, tipo) VALUES (?, ?, ?, ?)",
                (usuario, generate_password_hash(senha), nome or usuario, tipo)
            )
            self.conn.commit()
            return self.cursor.lastrowid
        except sqlite3.IntegrityError:
            return None

    def obter_usuario(self, usuario):
        self.cursor.execute("SELECT * FROM usuarios WHERE usuario = ?", (usuario,))
        row = self.cursor.fetchone()
        return dict(row) if row else None

    def obter_usuario_por_id(self, usuario_id):
        self.cursor.execute("SELECT * FROM usuarios WHERE id = ?", (usuario_id,))
        row = self.cursor.fetchone()
        return dict(row) if row else None

    def obter_usuarios(self):
        self.cursor.execute("SELECT id, usuario, nome, tipo, criado_em FROM usuarios ORDER BY criado_em")
        return [dict(row) for row in self.cursor.fetchall()]

    def contar_admins(self):
        self.cursor.execute("SELECT COUNT(*) as total FROM usuarios WHERE tipo = 'admin'")
        return self.cursor.fetchone()['total']

    def remover_usuario(self, usuario_id):
        self.cursor.execute("DELETE FROM usuarios WHERE id = ?", (usuario_id,))
        self.conn.commit()
        return self.cursor.rowcount > 0

    def verificar_login(self, usuario, senha):
        user = self.obter_usuario(usuario)
        if user and check_password_hash(user['senha_hash'], senha):
            return user
        return None

    def alterar_senha(self, usuario_id, nova_senha):
        self.cursor.execute(
            "UPDATE usuarios SET senha_hash = ? WHERE id = ?",
            (generate_password_hash(nova_senha), usuario_id)
        )
        self.conn.commit()

    # ------------------------------------------------------------------ #
    # Dispositivos
    # ------------------------------------------------------------------ #
    def adicionar_dispositivo(self, nome, potencia_watts):
        try:
            self.cursor.execute(
                "INSERT INTO dispositivos (nome, potencia_watts) VALUES (?, ?)",
                (nome, potencia_watts)
            )
            self.conn.commit()
            return self.cursor.lastrowid
        except sqlite3.IntegrityError:
            return None

    def remover_dispositivo(self, dispositivo_id):
        self.cursor.execute("DELETE FROM registros_consumo WHERE dispositivo_id = ?", (dispositivo_id,))
        self.cursor.execute("DELETE FROM dispositivos WHERE id = ?", (dispositivo_id,))
        self.conn.commit()
        return self.cursor.rowcount > 0

    def obter_dispositivos(self):
        self.cursor.execute("SELECT * FROM dispositivos ORDER BY nome")
        return [dict(row) for row in self.cursor.fetchall()]

    def obter_dispositivo(self, dispositivo_id):
        self.cursor.execute("SELECT * FROM dispositivos WHERE id = ?", (dispositivo_id,))
        row = self.cursor.fetchone()
        return dict(row) if row else None

    def obter_dispositivo_por_nome(self, nome):
        self.cursor.execute("SELECT * FROM dispositivos WHERE nome = ?", (nome,))
        row = self.cursor.fetchone()
        return dict(row) if row else None

    def obter_token_esp32(self):
        """Token que o ESP32 envia no cabeçalho X-Device-Token (criado na 1ª consulta)."""
        token = self.obter_config('esp32_token')
        if not token:
            token = self.regenerar_token_esp32()
        return token

    def regenerar_token_esp32(self):
        token = secrets.token_urlsafe(18)
        self.definir_config('esp32_token', token)
        return token

    def obter_dispositivos_vinculados(self):
        """Dispositivos com o botão 'Vinculado ao Arduino' ligado."""
        self.cursor.execute("SELECT * FROM dispositivos WHERE monitorado_arduino = 1 ORDER BY nome")
        return [dict(row) for row in self.cursor.fetchall()]

    def definir_monitorado_arduino(self, dispositivo_id, ativo: bool):
        self.cursor.execute(
            "UPDATE dispositivos SET monitorado_arduino = ? WHERE id = ?",
            (1 if ativo else 0, dispositivo_id)
        )
        self.conn.commit()

    # ------------------------------------------------------------------ #
    # Registro manual (equivalente ao "Monitorar Dispositivos" do app desktop)
    # ------------------------------------------------------------------ #
    def registrar_consumo_manual(self, dispositivo_id, tempo_ligado_horas):
        dispositivo = self.obter_dispositivo(dispositivo_id)
        if not dispositivo:
            return None
        consumo_kwh = (dispositivo['potencia_watts'] * tempo_ligado_horas) / 1000
        agora = datetime.now()
        self.cursor.execute('''
            INSERT INTO registros_consumo (data, hora, dispositivo_id, tempo_ligado, consumo_kwh, origem)
            VALUES (?, ?, ?, ?, ?, 'manual')
        ''', (agora.strftime('%Y-%m-%d'), agora.strftime('%H:%M:%S'), dispositivo_id, tempo_ligado_horas, consumo_kwh))
        self.conn.commit()
        return consumo_kwh

    # ------------------------------------------------------------------ #
    # Leitura vinda do Arduino / simulador
    # ------------------------------------------------------------------ #
    def registrar_leitura_arduino(self, dispositivo_id, potencia_watts, intervalo_segundos):
        """Recebe uma leitura instantânea de potência (W) referente a um intervalo
        de tempo (s) e converte em energia consumida (kWh)."""
        dispositivo = self.obter_dispositivo(dispositivo_id)
        if not dispositivo:
            return None

        consumo_kwh = (potencia_watts * (intervalo_segundos / 3600)) / 1000
        tempo_ligado_horas = intervalo_segundos / 3600
        agora = datetime.now()

        self.cursor.execute('''
            INSERT INTO registros_consumo (data, hora, dispositivo_id, tempo_ligado, consumo_kwh, origem)
            VALUES (?, ?, ?, ?, ?, 'arduino')
        ''', (agora.strftime('%Y-%m-%d'), agora.strftime('%H:%M:%S'), dispositivo_id,
              tempo_ligado_horas, consumo_kwh))

        self.cursor.execute('''
            UPDATE dispositivos SET potencia_atual = ?, ultima_leitura = ?, monitorado_arduino = 1
            WHERE id = ?
        ''', (potencia_watts, agora.isoformat(), dispositivo_id))

        self.conn.commit()
        return consumo_kwh

    def ultimas_leituras(self):
        """Usado pelo dashboard para exibir potência 'ao vivo' de cada dispositivo."""
        self.cursor.execute('''
            SELECT id, nome, potencia_watts, potencia_atual, monitorado_arduino, ultima_leitura
            FROM dispositivos
            ORDER BY nome
        ''')
        return [dict(row) for row in self.cursor.fetchall()]

    # ------------------------------------------------------------------ #
    # Relatórios
    # ------------------------------------------------------------------ #
    def obter_relatorio_agrupado(self):
        self.cursor.execute('''
            SELECT date(r.data) as data, d.id as dispositivo_id, d.nome,
                   SUM(r.tempo_ligado) as tempo_total, SUM(r.consumo_kwh) as consumo_total,
                   r.origem
            FROM registros_consumo r
            JOIN dispositivos d ON r.dispositivo_id = d.id
            GROUP BY date(r.data), d.id, r.origem
            ORDER BY date(r.data) DESC
        ''')
        return [dict(row) for row in self.cursor.fetchall()]

    def obter_resumo_hoje(self, tarifa_kwh):
        hoje = datetime.now().strftime('%Y-%m-%d')
        self.cursor.execute('''
            SELECT COALESCE(SUM(consumo_kwh), 0) as total_kwh
            FROM registros_consumo WHERE data = ?
        ''', (hoje,))
        total_kwh = self.cursor.fetchone()['total_kwh']
        return {
            'consumo_kwh': total_kwh,
            'custo': total_kwh * tarifa_kwh
        }

    # ------------------------------------------------------------------ #
    # Resumo diário / mensal (usado na tabela do relatório)
    # ------------------------------------------------------------------ #
    def obter_meses_com_dados(self):
        """Lista de meses ('AAAA-MM') que têm registros, do mais recente ao mais antigo."""
        self.cursor.execute(
            "SELECT DISTINCT strftime('%Y-%m', data) AS mes FROM registros_consumo ORDER BY mes DESC"
        )
        return [row['mes'] for row in self.cursor.fetchall()]

    def obter_consumo_diario(self, mes, ate_dia=None):
        """Consumo (kWh) e horas somados por dia dentro do mês ('AAAA-MM').
        Se ate_dia for informado, considera só os dias 1..ate_dia."""
        sql = (
            "SELECT date(data) AS data, SUM(consumo_kwh) AS consumo_kwh, SUM(tempo_ligado) AS horas "
            "FROM registros_consumo WHERE strftime('%Y-%m', data) = ?"
        )
        params = [mes]
        if ate_dia is not None:
            sql += " AND CAST(strftime('%d', data) AS INTEGER) <= ?"
            params.append(ate_dia)
        sql += " GROUP BY date(data) ORDER BY date(data)"
        self.cursor.execute(sql, params)
        return [dict(row) for row in self.cursor.fetchall()]

    def obter_consumo_do_dia(self, data):
        """Consumo (kWh) de um dia ('AAAA-MM-DD'); None se não houver nenhum registro."""
        self.cursor.execute(
            "SELECT SUM(consumo_kwh) AS kwh, COUNT(*) AS n FROM registros_consumo WHERE date(data) = ?",
            (data,)
        )
        row = self.cursor.fetchone()
        return row['kwh'] if row and row['n'] else None

    def deletar_registro_do_dia(self, data, dispositivo_id):
        self.cursor.execute(
            "DELETE FROM registros_consumo WHERE date(data) = ? AND dispositivo_id = ?",
            (data, dispositivo_id)
        )
        self.conn.commit()
        return self.cursor.rowcount > 0

    # ------------------------------------------------------------------ #
    # Tarifa (R$/kWh) — histórico por mês
    # ------------------------------------------------------------------ #
    # Reserva usada só enquanto nenhuma tarifa foi gravada (a consulta à ANEEL roda
    # sozinha em segundo plano e substitui este valor). Coelba, B1 residencial
    # convencional: TE + TUSD = 0,25765 + 0,62008 R$/kWh (REH 3.578/2026, vigência
    # 22/04/2026). O valor antigo, 0,18895, não correspondia a nenhuma tarifa.
    TARIFA_PADRAO = 0.87773

    def definir_tarifa(self, mes_referencia, tarifa_kwh, distribuidora, fonte='manual'):
        """Cria ou substitui a tarifa de um mês (formato 'AAAA-MM')."""
        self.cursor.execute('''
            INSERT INTO tarifas (mes_referencia, distribuidora, tarifa_kwh, fonte, atualizado_em)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(mes_referencia) DO UPDATE SET
                distribuidora = excluded.distribuidora,
                tarifa_kwh = excluded.tarifa_kwh,
                fonte = excluded.fonte,
                atualizado_em = CURRENT_TIMESTAMP
        ''', (mes_referencia, distribuidora, tarifa_kwh, fonte))
        self.conn.commit()

    def obter_tarifa_mes(self, mes_referencia):
        """Tarifa vigente para o mês informado ('AAAA-MM'). Se esse mês
        específico não tiver tarifa cadastrada, usa a mais recente
        anterior a ele (a tarifa continua valendo até ser atualizada)."""
        self.cursor.execute('''
            SELECT * FROM tarifas
            WHERE mes_referencia <= ?
            ORDER BY mes_referencia DESC
            LIMIT 1
        ''', (mes_referencia,))
        row = self.cursor.fetchone()
        if row:
            return dict(row)
        return {
            'mes_referencia': mes_referencia,
            'distribuidora': None,
            'tarifa_kwh': self.TARIFA_PADRAO,
            'fonte': 'padrao',
            'atualizado_em': None,
        }

    def obter_historico_tarifas(self):
        self.cursor.execute("SELECT * FROM tarifas ORDER BY mes_referencia DESC")
        return [dict(row) for row in self.cursor.fetchall()]

    # ------------------------------------------------------------------ #
    # Configurações (chave/valor simples)
    # ------------------------------------------------------------------ #
    def obter_config(self, chave, padrao=None):
        self.cursor.execute("SELECT valor FROM configuracoes WHERE chave = ?", (chave,))
        row = self.cursor.fetchone()
        return row['valor'] if row else padrao

    def definir_config(self, chave, valor):
        self.cursor.execute('''
            INSERT INTO configuracoes (chave, valor) VALUES (?, ?)
            ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor
        ''', (chave, valor))
        self.conn.commit()

    def fechar_conexao(self):
        c = getattr(self._local, 'conn', None)
        if c is not None:
            c.close()
            self._local.conn = None
