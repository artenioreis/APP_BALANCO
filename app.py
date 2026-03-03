from flask import Flask, render_template, request, jsonify, send_file
import pyodbc
import sqlite3
import os
from datetime import datetime
from config import Config

app = Flask(__name__)
app.config.from_object(Config)

# Criar pastas se não existirem
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
os.makedirs('database', exist_ok=True)

# ============ CONEXÕES ============

def get_sql_server_connection():
    """Conecta ao SQL Server com encoding correto"""
    try:
        conn_str = (
            f"Driver={app.config['SQL_SERVER_DRIVER']};"
            f"Server={app.config['SQL_SERVER_HOST']};"
            f"Database={app.config['SQL_SERVER_DATABASE']};"
            f"UID={app.config['SQL_SERVER_USER']};"
            f"PWD={app.config['SQL_SERVER_PASSWORD']};"
            f"TrustServerCertificate=yes;"
        )
        conn = pyodbc.connect(conn_str)
        conn.setdecoding(pyodbc.SQL_CHAR, encoding='latin-1')
        conn.setdecoding(pyodbc.SQL_WCHAR, encoding='utf-16le')
        conn.setencoding(encoding='utf-8')
        return conn
    except Exception as e:
        print(f"❌ Erro ao conectar SQL Server: {e}")
        return None

def get_sqlite_connection():
    """Conecta ao SQLite local"""
    conn = sqlite3.connect(app.config['SQLITE_DB'])
    conn.row_factory = sqlite3.Row
    sqlite3.register_adapter(datetime, lambda val: val.isoformat())
    return conn

def init_sqlite_db():
    """Inicializa o banco SQLite"""
    conn = get_sqlite_connection()
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS coleta (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cod_produt INTEGER,
            cod_lote TEXT,
            dat_fabric TEXT,
            dat_vencim TEXT,
            qtd_saldo INTEGER DEFAULT 0,
            descricao TEXT,
            fantasia TEXT,
            cod_locfis TEXT,
            prc_venda REAL,
            prc_cusliqent REAL,
            unidade_venda TEXT,
            cod_ean TEXT UNIQUE,
            ean13_ok INTEGER,
            data_importacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS contagem_eans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cod_ean TEXT UNIQUE,
            qtd_saldo INTEGER,
            data_importacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()

init_sqlite_db()

# ============ FUNÇÕES AUXILIARES ============

def formatar_data_ddmmaaaa(data_str):
    """Formata data para dd/mm/aaaa (10 caracteres)"""
    if not data_str or str(data_str).strip() == '':
        return '          ' 
    try:
        data_str = str(data_str).strip()
        formatos = ['%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%Y/%m/%d', '%d.%m.%Y']
        for fmt in formatos:
            try:
                data_obj = datetime.strptime(data_str, fmt)
                return data_obj.strftime('%d/%m/%Y')
            except ValueError:
                continue
        return data_str[:10].ljust(10)
    except Exception:
        return '          '

# ============ ROTAS ============

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/estabelecimentos', methods=['GET'])
def get_estabelecimentos():
    try:
        conn = get_sql_server_connection()
        if not conn: return jsonify({'erro': 'Falha na conexão'}), 500
        cursor = conn.cursor()
        cursor.execute('SELECT DISTINCT Cod_Estabe FROM PRLOT ORDER BY Cod_Estabe')
        estabelecimentos = [row[0] for row in cursor.fetchall()]
        conn.close()
        return jsonify({'estabelecimentos': estabelecimentos})
    except Exception as e:
        return jsonify({'erro': str(e)}), 500

@app.route('/api/buscar-coleta', methods=['POST'])
def buscar_coleta():
    try:
        data = request.json
        cod_estabe = data.get('cod_estabe')
        conn_sql = get_sql_server_connection()
        if not conn_sql: return jsonify({'erro': 'Erro conexão SQL'}), 500
        cursor = conn_sql.cursor()
        query = '''
        SELECT
            lt.Cod_Produt, ISNULL(lt.Cod_Lote, '*') AS Cod_Lote,
            lt.Dat_Fabric, lt.Dat_Vencim, SUM(lt.Qtd_Saldo) AS QtdSld,
            p.Descricao, f.Fantasia, dp.Cod_LocFis, pr.Prc_Venda,
            p.Unidade_Venda, p.Cod_EAN, dbo.FN_EAN13Ok(p.Cod_EAN) AS EAN13Ok
        FROM PRXES pr
        LEFT JOIN DPXPR dp ON dp.Cod_Estabe = pr.Cod_Estabe AND dp.Cod_Produt = pr.Cod_Produt
        LEFT JOIN PRLOT lt ON pr.Cod_Estabe = lt.Cod_Estabe AND pr.Cod_Produt = lt.Cod_Produt
        LEFT JOIN PRODU p ON pr.Cod_Produt = p.Codigo
        LEFT JOIN FABRI f ON p.Cod_Fabricante = f.Codigo
        WHERE lt.Cod_Estabe = ? AND lt.Qtd_Saldo > 0 AND p.Tipo = '00'
        GROUP BY lt.Cod_Produt, ISNULL(lt.Cod_Lote, '*'), lt.Dat_Fabric, lt.Dat_Vencim, 
                 p.Descricao, f.Fantasia, dp.Cod_LocFis, pr.Prc_Venda, p.Unidade_Venda, 
                 p.Cod_EAN, dbo.FN_EAN13Ok(p.Cod_EAN)
        ORDER BY p.Cod_EAN;
        '''
        cursor.execute(query, (cod_estabe,))
        rows = cursor.fetchall()
        conn_sqlite = get_sqlite_connection()
        cursor_sqlite = conn_sqlite.cursor()
        cursor_sqlite.execute('DELETE FROM coleta')
        for row in rows:
            try:
                cursor_sqlite.execute('''
                    INSERT INTO coleta (cod_produt, cod_lote, dat_fabric, dat_vencim, qtd_saldo,
                        descricao, fantasia, cod_locfis, prc_venda, unidade_venda, cod_ean, ean13_ok)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (row[0], str(row[1]), str(row[2]), str(row[3]), int(row[4]), str(row[5]), 
                      str(row[6]), str(row[7]), float(row[8]), str(row[9]), str(row[10]), int(row[11])))
            except sqlite3.IntegrityError: continue
        conn_sqlite.commit()
        conn_sqlite.close()
        return jsonify({'sucesso': True, 'quantidade': len(rows)})
    except Exception as e:
        return jsonify({'erro': str(e)}), 500

@app.route('/api/upload-contagem', methods=['POST'])
def upload_contagem():
    try:
        file = request.files['file']
        conteudo = file.read().decode('utf-8', errors='ignore').strip().split('\n')
        conn = get_sqlite_connection()
        cursor = conn.cursor()
        cursor.execute('DELETE FROM contagem_eans')
        for linha in conteudo:
            partes = linha.split(';')
            if len(partes) >= 4:
                cursor.execute('INSERT INTO contagem_eans (cod_ean, qtd_saldo) VALUES (?, ?)', 
                               (partes[2].strip(), int(partes[3].strip())))
        conn.commit()
        conn.close()
        return jsonify({'sucesso': True})
    except Exception as e:
        return jsonify({'erro': str(e)}), 500

@app.route('/api/gerar-coleta', methods=['GET'])
def gerar_coleta():
    """Geração do arquivo COLETA.txt ajustada conforme solicitação de espaços"""
    try:
        conn = get_sqlite_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT c.cod_ean, ce.qtd_saldo, c.cod_lote, c.dat_vencim, c.dat_fabric 
            FROM contagem_eans ce
            INNER JOIN coleta c ON ce.cod_ean = c.cod_ean
            ORDER BY c.cod_ean
        ''')
        produtos = cursor.fetchall()
        linhas = []
        for p in produtos:
            # AJUSTE SOLICITADO NAS POSIÇÕES E PREENCHIMENTOS:
            # 1-15: Cod_EAN (13 chars + 2 espaços)
            ean = str(p[0]).strip().ljust(15)[:15]
            # 16-21: QtdSld (6 caracteres preencher com ESPAÇO)
            qtd = str(p[1]).strip().ljust(6)[:6]
            # 22-42: Lote (21 caracteres preencher com ESPAÇO)
            lote = str(p[2]).strip().ljust(21)[:21]
            # 43-53: Data Vencimento (10 chars + 1 espaço)
            venc = (formatar_data_ddmmaaaa(p[3]) + ' ').ljust(11)[:11]
            # 54-64: Data Fabricação (10 chars + 1 espaço)
            fabr = (formatar_data_ddmmaaaa(p[4]) + ' ').ljust(11)[:11]
            
            linhas.append(f"{ean}{qtd}{lote}{venc}{fabr}")
        conn.close()
        caminho = os.path.join(app.config['UPLOAD_FOLDER'], 'COLETA.txt')
        with open(caminho, 'w', encoding='utf-8') as f:
            f.write('\n'.join(linhas))
        return send_file(caminho, as_attachment=True, download_name='COLETA.txt')
    except Exception as e:
        return jsonify({'erro': str(e)}), 500

@app.route('/api/dados-coleta', methods=['GET'])
def dados_coleta():
    try:
        conn = get_sqlite_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT c.*, ce.qtd_saldo as qtd_contada FROM coleta c
            INNER JOIN contagem_eans ce ON c.cod_ean = ce.cod_ean
        ''')
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        return jsonify({'dados': rows, 'total': len(rows)})
    except Exception as e:
        return jsonify({'erro': str(e)}), 500

if __name__ == '__main__':
    app.run(debug=True, host='127.0.0.1', port=5000)