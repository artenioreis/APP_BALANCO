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

        # IMPORTANTE: Configurar encoding para Latin-1 (CP1252)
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

    # Registrar adaptador para datetime (remove DeprecationWarning)
    sqlite3.register_adapter(datetime, lambda val: val.isoformat())

    return conn

def init_sqlite_db():
    """Inicializa o banco SQLite com a tabela de coleta"""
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

    # Tabela para armazenar EANs do CONTAGEM.TXT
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
    print("✅ Banco SQLite inicializado")

# Inicializar banco ao iniciar a app
init_sqlite_db()

# ============ FUNÇÕES AUXILIARES ============

def formatar_data_ddmmaaaa(data_str):
    """Formata data para dd/mm/aaaa (10 caracteres)"""
    if not data_str or data_str.strip() == '':
        return '          '  # 10 espaços

    try:
        data_str = str(data_str).strip()

        # Tenta vários formatos de data
        formatos = [
            '%Y-%m-%d',      # 2025-04-23
            '%d/%m/%Y',      # 23/04/2025
            '%d-%m-%Y',      # 23-04-2025
            '%Y/%m/%d',      # 2025/04/23
            '%d.%m.%Y',      # 23.04.2025
        ]

        for fmt in formatos:
            try:
                data_obj = datetime.strptime(data_str, fmt)
                return data_obj.strftime('%d/%m/%Y')
            except ValueError:
                continue

        # Se nenhum formato funcionar, retorna como está (truncado a 10 chars)
        if len(data_str) >= 10:
            return data_str[:10]
        else:
            return data_str.ljust(10)

    except Exception as e:
        print(f"⚠️  Erro ao formatar data '{data_str}': {e}")
        return '          '  # 10 espaços

# ============ ROTAS ============

@app.route('/')
def index():
    """Página inicial com formulário"""
    return render_template('index.html')

@app.route('/api/estabelecimentos', methods=['GET'])
def get_estabelecimentos():
    """Retorna lista de estabelecimentos do SQL Server"""
    try:
        conn = get_sql_server_connection()
        if not conn:
            return jsonify({'erro': 'Falha na conexão com SQL Server'}), 500

        cursor = conn.cursor()
        # Query simples para teste
        cursor.execute('SELECT DISTINCT Cod_Estabe FROM PRLOT ORDER BY Cod_Estabe')
        estabelecimentos = [row[0] for row in cursor.fetchall()]

        conn.close()
        print(f"✅ Estabelecimentos carregados: {estabelecimentos}")
        return jsonify({'estabelecimentos': estabelecimentos})
    except Exception as e:
        print(f"❌ Erro ao buscar estabelecimentos: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'erro': f'Erro ao buscar estabelecimentos: {str(e)}'}), 500

@app.route('/api/buscar-coleta', methods=['POST'])
def buscar_coleta():
    """Busca dados do SQL Server e popula o SQLite"""
    try:
        data = request.json
        cod_estabe = data.get('cod_estabe')

        if cod_estabe is None or cod_estabe == '':
            return jsonify({'erro': 'Estabelecimento não informado'}), 400

        print(f"\n🔍 Buscando coleta para estabelecimento: {cod_estabe}")

        conn_sql = get_sql_server_connection()
        if not conn_sql:
            return jsonify({'erro': 'Falha na conexão com SQL Server'}), 500

        cursor = conn_sql.cursor()

        # Query conforme especificado - SEM a função FN_EAN13Ok
        query = '''
        Select Distinct 
            lt.Cod_Produt, 
            Isnull(lt.Cod_Lote, '*') as Cod_Lote, 
            Cast(lt.Dat_Fabric as varchar(10)) as Dat_Fabric,
            Cast(lt.Dat_Vencim as varchar(10)) as Dat_Vencim, 
            sum(lt.Qtd_Saldo) as QtdSld,         
            p.Descricao, 
            f.Fantasia, 
            dp.Cod_LocFis, 
            pr.Prc_Venda,
            pr.Prc_CusLiqEnt,
            p.Unidade_Venda, 
            p.Cod_EAN
        From PRXES pr      
        Left Join DPXPR dp on (dp.Cod_Estabe = pr.Cod_Estabe And dp.Cod_Produt = pr.Cod_Produt)       
        Left Join PRLOT lt on (pr.Cod_Estabe = lt.Cod_Estabe And pr.Cod_Produt = lt.Cod_Produt)       
        Left Join PRODU p on (pr.Cod_Produt = p.Codigo)         
        Left Join FABRI f on (p.Cod_Fabricante = f.Codigo)      
        Where lt.Cod_Estabe = ?
          and lt.Qtd_Saldo > 0
          And p.Tipo = '00'         
        Group by 
            lt.Cod_Produt, 
            lt.Cod_Lote, 
            lt.Dat_Fabric,
            lt.Dat_Vencim, 
            p.Descricao, 
            f.Fantasia, 
            dp.Cod_LocFis, 
            pr.Prc_Venda, 
            pr.Prc_CusLiqEnt,
            p.Unidade_Venda, 
            p.Cod_EAN          
        Order By p.Cod_EAN
        '''

        cursor.execute(query, (cod_estabe,))
        rows = cursor.fetchall()

        print(f"✅ Query retornou {len(rows)} linhas")

        # Limpar dados anteriores no SQLite
        conn_sqlite = get_sqlite_connection()
        cursor_sqlite = conn_sqlite.cursor()
        cursor_sqlite.execute('DELETE FROM coleta')

        # Inserir dados do SQL Server no SQLite
        inseridos = 0
        for idx, row in enumerate(rows):
            try:
                # Converter valores None para strings vazias
                cod_produt = row[0] if row[0] is not None else 0
                cod_lote = str(row[1]) if row[1] is not None else '*'
                dat_fabric = str(row[2]) if row[2] is not None else ''
                dat_vencim = str(row[3]) if row[3] is not None else ''
                qtd_saldo = int(row[4]) if row[4] is not None else 0
                descricao = str(row[5]) if row[5] is not None else ''
                fantasia = str(row[6]) if row[6] is not None else ''
                cod_locfis = str(row[7]) if row[7] is not None else ''
                prc_venda = float(row[8]) if row[8] is not None else 0.0
                prc_cusliqent = float(row[9]) if row[9] is not None else 0.0
                unidade_venda = str(row[10]) if row[10] is not None else ''
                cod_ean = str(row[11]) if row[11] is not None else ''

                cursor_sqlite.execute('''
                    INSERT INTO coleta (
                        cod_produt, cod_lote, dat_fabric, dat_vencim, qtd_saldo,
                        descricao, fantasia, cod_locfis, prc_venda, prc_cusliqent,
                        unidade_venda, cod_ean, ean13_ok
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    cod_produt, cod_lote, dat_fabric, dat_vencim, qtd_saldo,
                    descricao, fantasia, cod_locfis, prc_venda, prc_cusliqent,
                    unidade_venda, cod_ean, 1
                ))
                inseridos += 1

            except sqlite3.IntegrityError:
                # EAN duplicado, atualizar ao invés de inserir
                cursor_sqlite.execute('''
                    UPDATE coleta SET 
                        cod_produt = ?, cod_lote = ?, dat_fabric = ?, dat_vencim = ?, 
                        qtd_saldo = ?, descricao = ?, fantasia = ?, cod_locfis = ?, 
                        prc_venda = ?, prc_cusliqent = ?, unidade_venda = ?
                    WHERE cod_ean = ?
                ''', (
                    cod_produt, cod_lote, dat_fabric, dat_vencim, qtd_saldo,
                    descricao, fantasia, cod_locfis, prc_venda, prc_cusliqent,
                    unidade_venda, cod_ean
                ))
                inseridos += 1
            except Exception as e:
                print(f"⚠️  Erro ao inserir linha {idx}: {e}")
                continue

        conn_sqlite.commit()
        conn_sqlite.close()
        conn_sql.close()

        print(f"✅ {inseridos} registros inseridos no SQLite")

        return jsonify({
            'sucesso': True,
            'mensagem': f'{inseridos} produtos importados com sucesso',
            'quantidade': inseridos
        })
    except Exception as e:
        print(f"❌ Erro na busca de coleta: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'erro': f'Erro: {str(e)}'}), 500

@app.route('/api/upload-contagem', methods=['POST'])
def upload_contagem():
    """Processa arquivo CONTAGEM.TXT e armazena EANs para posterior geração de COLETA"""
    try:
        if 'file' not in request.files:
            return jsonify({'erro': 'Nenhum arquivo enviado'}), 400

        file = request.files['file']
        if file.filename == '':
            return jsonify({'erro': 'Arquivo vazio'}), 400

        print(f"\n📤 Processando arquivo: {file.filename}")

        # Ler arquivo com tratamento de encoding
        try:
            conteudo = file.read().decode('utf-8').strip().split('\n')
        except UnicodeDecodeError:
            conteudo = file.read().decode('latin-1').strip().split('\n')

        conn = get_sqlite_connection()
        cursor = conn.cursor()

        # Limpar EANs anteriores
        cursor.execute('DELETE FROM contagem_eans')

        atualizados = 0
        erros = []
        eans_processados = []

        for linha in conteudo:
            if not linha.strip():
                continue

            try:
                # Formato esperado: campo1;campo2;Cod_EAN;QtdSld;Data
                partes = linha.split(';')
                if len(partes) < 4:
                    erros.append(f"Linha inválida: {linha}")
                    continue

                cod_ean = partes[2].strip()
                qtd_saldo = int(partes[3].strip())

                # Armazenar EAN e quantidade na tabela contagem_eans
                cursor.execute(
                    'INSERT INTO contagem_eans (cod_ean, qtd_saldo) VALUES (?, ?)',
                    (cod_ean, qtd_saldo)
                )

                eans_processados.append(cod_ean)
                atualizados += 1

            except ValueError:
                erros.append(f"Erro ao converter quantidade na linha: {linha}")
            except sqlite3.IntegrityError:
                # EAN duplicado no arquivo
                erros.append(f"EAN duplicado no arquivo: {cod_ean}")
            except Exception as e:
                erros.append(f"Erro na linha '{linha}': {str(e)}")

        conn.commit()
        conn.close()

        print(f"✅ {atualizados} EANs processados do CONTAGEM.TXT")
        print(f"⚠️  {len(erros)} erros encontrados")

        return jsonify({
            'sucesso': True,
            'atualizados': atualizados,
            'erros': erros,
            'total_erros': len(erros),
            'eans': eans_processados
        })
    except Exception as e:
        print(f"❌ Erro no upload: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'erro': str(e)}), 500

@app.route('/api/gerar-coleta', methods=['GET'])
def gerar_coleta():
    """Gera arquivo COLETA.txt com APENAS os produtos que estão no CONTAGEM.TXT"""
    try:
        conn = get_sqlite_connection()
        cursor = conn.cursor()

        # Buscar EANs do CONTAGEM.TXT
        cursor.execute('SELECT cod_ean, qtd_saldo FROM contagem_eans ORDER BY cod_ean')
        contagem_eans = cursor.fetchall()

        if not contagem_eans:
            return jsonify({'erro': 'Nenhum arquivo CONTAGEM.TXT foi processado. Faça upload primeiro!'}), 400

        print(f"\n💾 Gerando COLETA.txt com {len(contagem_eans)} EANs do CONTAGEM.TXT")

        # Buscar dados dos produtos que estão no CONTAGEM.TXT
        linhas = []
        encontrados = 0
        nao_encontrados = 0

        for contagem_row in contagem_eans:
            cod_ean_contagem = contagem_row[0]
            qtd_contagem = contagem_row[1]

            # Buscar o produto na tabela coleta pelo EAN
            cursor.execute('''
                SELECT cod_ean, qtd_saldo, cod_lote, dat_vencim, dat_fabric
                FROM coleta
                WHERE cod_ean = ?
            ''', (cod_ean_contagem,))

            produto = cursor.fetchone()

            if produto:
                encontrados += 1
                cod_ean = str(produto[0] if produto[0] else '').strip()
                qtd_saldo = qtd_contagem  # Usar quantidade do CONTAGEM.TXT
                cod_lote = str(produto[2] if produto[2] else '').strip()
                dat_vencim_raw = str(produto[3] if produto[3] else '').strip()
                dat_fabric_raw = str(produto[4] if produto[4] else '').strip()

                # Formatar datas corretamente
                dat_vencim = formatar_data_ddmmaaaa(dat_vencim_raw)
                dat_fabric = formatar_data_ddmmaaaa(dat_fabric_raw)

                # Posições conforme especificado (EXATAMENTE):
                # 1-15: Cod_EAN (13 caracteres + 2 espaços)
                # 16-21: QtdSld (6 caracteres, alinhado à direita com zeros)
                # 22-42: Lote (21 caracteres, alinhado à esquerda com espaços)
                # 43-53: Data Vencimento (11 caracteres: 10 dígitos + 1 espaço)
                # 54-64: Data Fabricação (11 caracteres: 10 dígitos + 1 espaço)

                # Posição 1-15: EAN com espaços à direita (15 chars total)
                pos_ean = cod_ean.ljust(15)[:15]

                # Posição 16-21: Quantidade com zeros à esquerda (6 chars total)
                pos_qtd = str(qtd_saldo).zfill(6)[-6:]

                # Posição 22-42: Lote com espaços à direita (21 chars total)
                pos_lote = cod_lote.ljust(21)[:21]

                # Posição 43-53: Data Vencimento (10 chars + 1 espaço = 11 chars total)
                pos_vencim = (dat_vencim + ' ').ljust(11)[:11]

                # Posição 54-64: Data Fabricação (10 chars + 1 espaço = 11 chars total)
                pos_fabric = (dat_fabric + ' ').ljust(11)[:11]

                linha = f"{pos_ean}{pos_qtd}{pos_lote}{pos_vencim}{pos_fabric}"
                linhas.append(linha)

                # Debug: mostrar primeira linha
                if encontrados == 1:
                    print(f"\n📋 Exemplo de linha gerada:")
                    print(f"Posição 1-15 (EAN):        '{pos_ean}' ({len(pos_ean)} chars)")
                    print(f"Posição 16-21 (QtdSld):    '{pos_qtd}' ({len(pos_qtd)} chars)")
                    print(f"Posição 22-42 (Lote):      '{pos_lote}' ({len(pos_lote)} chars)")
                    print(f"Posição 43-53 (Vencim):    '{pos_vencim}' ({len(pos_vencim)} chars)")
                    print(f"Posição 54-64 (Fabric):    '{pos_fabric}' ({len(pos_fabric)} chars)")
                    print(f"\n📄 Linha completa ({len(linha)} chars total):")
                    print(f"'{linha}'")
                    print(f"\nComparação com modelo esperado:")
                    print(f"'7899547543766       20    2505639              01/04/2027 23/04/2025'")
                    print(f"\nDetalhamento do modelo:")
                    print(f"EAN: '7899547543766  ' (13 dígitos + 2 espaços)")
                    print(f"QTD: '000020' (6 caracteres com zeros)")
                    print(f"LOT: '2505639              ' (7 chars + 14 espaços)")
                    print(f"VEN: '01/04/2027 ' (10 chars + 1 espaço)")
                    print(f"FAB: '23/04/2025 ' (10 chars + 1 espaço)")
            else:
                nao_encontrados += 1
                print(f"⚠️  EAN não encontrado na coleta: {cod_ean_contagem}")

        conn.close()

        if not linhas:
            return jsonify({
                'erro': f'Nenhum produto do CONTAGEM.TXT foi encontrado na coleta. Encontrados: {encontrados}, Não encontrados: {nao_encontrados}'
            }), 400

        # Salvar arquivo
        caminho = os.path.join(app.config['UPLOAD_FOLDER'], 'COLETA.txt')
        with open(caminho, 'w', encoding='utf-8') as f:
            f.write('\n'.join(linhas))

        print(f"\n✅ Arquivo gerado com sucesso: {caminho}")
        print(f"Total de linhas: {len(linhas)}")
        print(f"Encontrados: {encontrados}, Não encontrados: {nao_encontrados}")

        return send_file(caminho, as_attachment=True, download_name='COLETA.txt')
    except Exception as e:
        print(f"❌ Erro ao gerar coleta: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'erro': str(e)}), 500

@app.route('/api/dados-coleta', methods=['GET'])
def dados_coleta():
    """Retorna dados atuais da coleta para visualização"""
    try:
        conn = get_sqlite_connection()
        cursor = conn.cursor()

        cursor.execute('SELECT * FROM coleta ORDER BY cod_ean')
        rows = cursor.fetchall()
        conn.close()

        dados = [dict(row) for row in rows]
        return jsonify({'dados': dados, 'total': len(dados)})
    except Exception as e:
        print(f"❌ Erro ao buscar dados: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'erro': str(e)}), 500

# ============ TRATAMENTO DE ERROS ============

@app.errorhandler(404)
def nao_encontrado(error):
    return jsonify({'erro': 'Página não encontrada'}), 404

@app.errorhandler(500)
def erro_interno(error):
    return jsonify({'erro': 'Erro interno do servidor'}), 500

# ============ INICIALIZAÇÃO ============

if __name__ == '__main__':
    print("\n" + "="*60)
    print("🚀 SISTEMA DE COLETA DE PRODUTOS")
    print("="*60)
    print("📍 Acessar em: http://127.0.0.1:5000")
    print("⏹️  Pressione CTRL+C para parar")
    print("="*60 + "\n")

    app.run(debug=True, host='127.0.0.1', port=5000)