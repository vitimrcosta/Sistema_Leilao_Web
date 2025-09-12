from flask import Flask, render_template, request, redirect, url_for, session, g, flash, jsonify
from flask_socketio import SocketIO, emit
from functools import wraps
from models.leilao import Leilao, EstadoLeilao
from models.participante import Participante
from models.lance import Lance
from models.gerenciador_leiloes import GerenciadorLeiloes
from models.database import get_db, create_db_tables, SessionLocal
from sqlalchemy.exc import IntegrityError
import os
from datetime import datetime
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
from werkzeug.utils import secure_filename

load_dotenv()

load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = 'dev_secret_key'
app.config['UPLOAD_FOLDER'] = 'static/uploads'
app.config['SERVER_NAME'] = '127.0.0.1:5000' # Configure o nome do seu servidor e porta
app.config['PREFERRED_URL_SCHEME'] = 'http' # Configure o esquema de URL preferido
socketio = SocketIO(app)
scheduler = BackgroundScheduler(daemon=True)

if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'])

def job_abrir_leilao(leilao_id):
    with app.app_context():
        db = SessionLocal()
        try:
            gerenciador = GerenciadorLeiloes(db)
            gerenciador.abrir_leilao(leilao_id, datetime.now())
            print(f"Leilão {leilao_id} aberto automaticamente.")
        except ValueError as e:
            print(f"Erro ao abrir o leilão {leilao_id} automaticamente: {e}")
        finally:
            db.close()

def job_finalizar_leilao(leilao_id):
    with app.app_context():
        db = SessionLocal()
        try:
            gerenciador = GerenciadorLeiloes(db)
            leilao = gerenciador.encontrar_leilao_por_id(leilao_id)
            if leilao and leilao.imagem_arquivo:
                imagem_url = url_for('static', filename='uploads/' + leilao.imagem_arquivo, _external=True)
            else:
                imagem_url = url_for('static', filename='uploads/default.svg', _external=True)
            gerenciador.finalizar_leilao(leilao_id, datetime.now(), imagem_url=imagem_url)
            print(f"Leilão {leilao_id} finalizado automaticamente.")
        except ValueError as e:
            print(f"Erro ao finalizar o leilão {leilao_id} automaticamente: {e}")
        finally:
            db.close()

@app.before_request
def load_logged_in_user():
    participant_id = session.get('participant_id')
    if participant_id is None:
        g.user = None
    else:
        db = next(get_db())
        gerenciador = GerenciadorLeiloes(db)
        g.user = gerenciador.encontrar_participante_por_id(participant_id)

def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if g.user is None or g.user.role not in roles:
                flash("Acesso negado: Você não tem permissão para acessar esta página.", "danger")
                return redirect(url_for('index'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator

if not os.path.exists("leilao.db"):
    create_db_tables()

@app.route('/')
def index():
    if g.user is None:
        return redirect(url_for('login'))
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        pagination_data = gerenciador.listar_leiloes(page=page, per_page=per_page)
        leiloes = pagination_data['items']
        return render_template('index.html', leiloes=leiloes, pagination_data=pagination_data)
    finally:
        db.close()

@app.route('/criar_leilao', methods=['POST'])
@role_required('admin')
def criar_leilao():
    nome = request.form['nome']
    lance_minimo = float(request.form['lance_minimo'])
    data_inicio_str = request.form['data_inicio']
    data_fim_str = request.form['data_fim']
    imagem = request.files.get('imagem')

    db = next(get_db())
    try:
        data_inicio = datetime.strptime(data_inicio_str, '%Y-%m-%dT%H:%M')
        data_fim = datetime.strptime(data_fim_str, '%Y-%m-%dT%H:%M')

        imagem_arquivo = None
        if imagem:
            filename = secure_filename(imagem.filename)
            imagem_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            imagem.save(imagem_path)
            imagem_arquivo = filename

        gerenciador = GerenciadorLeiloes(db)
        novo_leilao = Leilao(nome=nome, lance_minimo=lance_minimo, data_inicio=data_inicio, data_fim=data_fim, imagem_arquivo=imagem_arquivo)
        gerenciador.adicionar_leilao(novo_leilao)
        scheduler.add_job(job_abrir_leilao, 'date', run_date=data_inicio, args=[novo_leilao.id], id=f'abrir_leilao_{novo_leilao.id}', replace_existing=True)
        scheduler.add_job(job_finalizar_leilao, 'date', run_date=data_fim, args=[novo_leilao.id], id=f'finalizar_leilao_{novo_leilao.id}', replace_existing=True)
        flash("Leilão criado e agendado com sucesso!", "success")
    except ValueError as e:
        flash(f"Erro ao criar leilão: {e}", "danger")
    finally:
        db.close()
    return redirect(url_for('index'))

@app.route('/leilao/<int:leilao_id>')
def detalhe_leilao(leilao_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        leilao = gerenciador.encontrar_leilao_por_id(leilao_id)
        return render_template('leilao.html', leilao=leilao)
    finally:
        db.close()

@app.route('/registrar', methods=['GET'])
def registrar_participante_form():
    return render_template('registrar_participante.html')

@app.route('/registrar', methods=['POST'])
def registrar_participante():
    nome = request.form['nome']
    cpf = request.form['cpf']
    email = request.form['email']
    data_nascimento_str = request.form['data_nascimento']
    password = request.form['password']
    password_confirm = request.form['password_confirm']
    if password != password_confirm:
        flash("As senhas não conferem.", "danger")
        return render_template('registrar_participante.html', nome=nome, cpf=cpf, email=email)
    db = next(get_db())
    try:
        data_nascimento = datetime.strptime(data_nascimento_str, '%Y-%m-%d')
        gerenciador = GerenciadorLeiloes(db)
        novo_participante = Participante(nome=nome, cpf=cpf, email=email, data_nascimento=data_nascimento, password=password)
        gerenciador.adicionar_participante(novo_participante)
        flash("Cadastro realizado com sucesso!", "success")
        return redirect(url_for('login'))
    except IntegrityError:
        flash("Erro: CPF ou E-mail já cadastrado.", "danger")
        return render_template('registrar_participante.html', nome=nome, cpf=cpf, email=email)
    except ValueError as e:
        flash(f"Erro de validação: {e}", "danger")
        return render_template('registrar_participante.html', nome=nome, cpf=cpf, email=email)
    finally:
        db.close()

@app.route('/leilao/<int:leilao_id>/lancar', methods=['POST'], endpoint='adicionar_lance')
def adicionar_lance(leilao_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        participante_id = session.get('participant_id')
        if not participante_id:
            return redirect(url_for('login'))
        valor = float(request.form['valor'])
        novo_lance = Lance(valor=valor, participante_id=participante_id, leilao_id=leilao_id, data_hora=datetime.now())
        gerenciador.adicionar_lance(leilao_id, novo_lance)
        participante = gerenciador.encontrar_participante_por_id(participante_id)
        socketio.emit('novo_lance', {'leilao_id': leilao_id, 'participante': participante.nome, 'valor': valor, 'data_hora': novo_lance.data_hora.strftime('%d/%m/%Y %H:%M:%S')})
        return redirect(url_for('detalhe_leilao', leilao_id=leilao_id))
    except ValueError as e:
        leilao = gerenciador.encontrar_leilao_por_id(leilao_id)
        flash(f"Erro ao adicionar lance: {e}", "danger")
        return render_template('leilao.html', leilao=leilao)
    finally:
        db.close()

@app.route('/leilao/<int:leilao_id>/abrir', methods=['POST'], endpoint='abrir_leilao')
def abrir_leilao(leilao_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        gerenciador.abrir_leilao(leilao_id, datetime.now())
        socketio.emit('leilao_aberto', {'leilao_id': leilao_id})
        flash("Leilão aberto com sucesso!", "success")
    except ValueError as e:
        flash(f"Erro ao abrir leilão: {e}", "danger")
    finally:
        db.close()
    return redirect(url_for('index'))

@app.route('/leilao/<int:leilao_id>/finalizar', methods=['POST'], endpoint='finalizar_leilao')
def finalizar_leilao(leilao_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        gerenciador.finalizar_leilao(leilao_id, datetime.now())
        leilao = gerenciador.encontrar_leilao_por_id(leilao_id)
        if leilao.estado == EstadoLeilao.FINALIZADO:
            vencedor = leilao.identificar_vencedor()
            socketio.emit('leilao_finalizado', {'leilao_id': leilao_id, 'vencedor': vencedor.participante.nome, 'valor': vencedor.valor})
        flash("Leilão finalizado com sucesso!", "success")
    except ValueError as e:
        flash(f"Erro ao finalizar leilão: {e}", "danger")
    finally:
        db.close()
    return redirect(url_for('detalhe_leilao', leilao_id=leilao_id))

@app.route('/leilao/<int:leilao_id>/mudar_status', methods=['POST'], endpoint='mudar_status_leilao')
@role_required('admin')
def mudar_status_leilao(leilao_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        novo_status = request.form['estado']
        gerenciador.mudar_status_leilao(leilao_id, novo_status)
        flash("Status do leilão alterado com sucesso!", "success")
    except ValueError as e:
        flash(f"Erro ao alterar status do leilão: {e}", "danger")
    finally:
        db.close()
    return redirect(url_for('detalhe_leilao', leilao_id=leilao_id))

@app.route('/participantes', endpoint='listar_participantes')
@role_required('admin', 'supervisor')
def listar_participantes():
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        participantes = gerenciador.listar_participantes()
        return render_template('participantes.html', participantes=participantes)
    finally:
        db.close()

@app.route('/participante/<int:participante_id>/remover', methods=['POST'], endpoint='remover_participante')
@role_required('admin')
def remover_participante(participante_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        gerenciador.remover_participante_por_id(participante_id)
        flash("Participante removido com sucesso!", "success")
    except ValueError as e:
        flash(f"Erro ao remover participante: {e}", "danger")
    finally:
        db.close()
    return redirect(url_for('listar_participantes'))

@app.route('/leilao/<int:leilao_id>/remover', methods=['POST'], endpoint='remover_leilao')
@role_required('admin')
def remover_leilao(leilao_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        gerenciador.remover_leilao(leilao_id)
        flash("Leilão removido com sucesso!", "success")
    except ValueError as e:
        flash(f"Erro ao remover leilão: {e}", "danger")
    finally:
        db.close()
    return redirect(url_for('index'))

@app.route('/leilao/<int:leilao_id>/editar', methods=['GET'], endpoint='editar_leilao_form')
@role_required('admin')
def editar_leilao_form(leilao_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        leilao = gerenciador.encontrar_leilao_por_id(leilao_id)
        return render_template('editar_leilao.html', leilao=leilao)
    finally:
        db.close()

@app.route('/leilao/<int:leilao_id>/editar', methods=['POST'], endpoint='editar_leilao')
@role_required('admin')
def editar_leilao(leilao_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        leilao = gerenciador.encontrar_leilao_por_id(leilao_id)
        if not leilao:
            flash("Leilão não encontrado!", "danger")
            return redirect(url_for('index'))

        nome = request.form['nome']
        lance_minimo = float(request.form['lance_minimo'])
        data_inicio_str = request.form['data_inicio']
        data_fim_str = request.form['data_fim']
        imagem = request.files.get('imagem')

        data_inicio = datetime.strptime(data_inicio_str, '%Y-%m-%dT%H:%M')
        data_fim = datetime.strptime(data_fim_str, '%Y-%m-%dT%H:%M')

        imagem_arquivo = leilao.imagem_arquivo
        if imagem:
            if leilao.imagem_arquivo:
                old_image_path = os.path.join(app.config['UPLOAD_FOLDER'], leilao.imagem_arquivo)
                if os.path.exists(old_image_path):
                    os.remove(old_image_path)

            filename = secure_filename(imagem.filename)
            imagem_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            imagem.save(imagem_path)
            imagem_arquivo = filename

        leilao = gerenciador.editar_leilao(
            leilao_id,
            novo_nome=nome,
            novo_lance_minimo=lance_minimo,
            nova_data_inicio=data_inicio,
            nova_data_fim=data_fim,
            nova_imagem_arquivo=imagem_arquivo
        )
        scheduler.add_job(job_abrir_leilao, 'date', run_date=data_inicio, args=[leilao.id], id=f'abrir_leilao_{leilao.id}', replace_existing=True)
        scheduler.add_job(job_finalizar_leilao, 'date', run_date=data_fim, args=[leilao.id], id=f'finalizar_leilao_{leilao.id}', replace_existing=True)
        flash("Leilão editado e reagendado com sucesso!", "success")
    except ValueError as e:
        flash(f"Erro ao editar leilão: {e}", "danger")
        return render_template('editar_leilao.html', leilao=leilao)
    finally:
        db.close()
    return redirect(url_for('index'))

@app.route('/participante/<int:participante_id>/editar', methods=['GET'], endpoint='editar_participante_form')
@role_required('admin')
def editar_participante_form(participante_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        participante = gerenciador.encontrar_participante_por_id(participante_id)
        return render_template('editar_participante.html', participante=participante)
    finally:
        db.close()

@app.route('/participante/<int:participante_id>/editar', methods=['POST'], endpoint='editar_participante')
@role_required('admin')
def editar_participante(participante_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        novos_dados = {
            'nome': request.form['nome'],
            'cpf': request.form['cpf'],
            'email': request.form['email'],
            'data_nascimento': datetime.strptime(request.form['data_nascimento'], '%Y-%m-%d'),
            'role': request.form['role']
        }
        password = request.form.get('password')
        if password:
            novos_dados['password'] = password
        gerenciador.editar_participante(participante_id, novos_dados)
        flash("Participante editado com sucesso!", "success")
    except (ValueError, IntegrityError) as e:
        flash(f"Erro ao atualizar: {e}", "danger")
    finally:
        db.close()
    return redirect(url_for('listar_participantes'))

@app.route('/adicionar_participante', methods=['POST'], endpoint='adicionar_participante')
@role_required('admin')
def adicionar_participante_admin():
    nome = request.form['nome']
    cpf = request.form['cpf']
    email = request.form['email']
    data_nascimento_str = request.form['data_nascimento']
    password = request.form['password']
    role = request.form['role']
    db = next(get_db())
    try:
        data_nascimento = datetime.strptime(data_nascimento_str, '%Y-%m-%d')
        gerenciador = GerenciadorLeiloes(db)
        novo_participante = Participante(nome=nome, cpf=cpf, email=email, data_nascimento=data_nascimento, password=password, role=role)
        gerenciador.adicionar_participante(novo_participante)
        flash("Participante adicionado com sucesso!", "success")
    except IntegrityError:
        flash("Erro: CPF ou E-mail já cadastrado.", "danger")
    except ValueError as e:
        flash(f"Erro de validação: {e}", "danger")
    finally:
        db.close()
    return redirect(url_for('listar_participantes'))

@app.route('/login', methods=['GET', 'POST'], endpoint='login')
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        db = next(get_db())
        try:
            gerenciador = GerenciadorLeiloes(db)
            participante = gerenciador.encontrar_participante_por_email(email)
            if participante and participante.check_password(password):
                session.clear()
                session['participant_id'] = participante.id
                flash("Login realizado com sucesso!", "success")
                return redirect(url_for('index'))
            flash("Credenciais inválidas.", "danger")
        finally:
            db.close()
    return render_template('login.html')

@app.route('/logout', endpoint='logout')
def logout():
    session.clear()
    flash("Você foi desconectado.", "info")
    return redirect(url_for('index'))

@app.route('/meus_lances', endpoint='meus_lances')
def meus_lances():
    if g.user is None:
        return redirect(url_for('login'))
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        if g.user.role == 'admin':
            lances = gerenciador.listar_todos_os_lances()
        else:
            lances = gerenciador.listar_lances_por_participante(g.user.id)
        return render_template('meus_lances.html', lances=lances)
    finally:
        db.close()

@app.route('/lance/<int:lance_id>/remover', methods=['POST'], endpoint='remover_lance')
@role_required('admin')
def remover_lance(lance_id):
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        gerenciador.remover_lance(lance_id)
        flash("Lance removido com sucesso!", "success")
    except ValueError as e:
        flash(f"Erro ao remover lance: {e}", "danger")
    finally:
        db.close()
    return redirect(url_for('meus_lances'))

@app.route('/perfil', methods=['GET', 'POST'], endpoint='perfil')
def perfil():
    if g.user is None:
        return redirect(url_for('login'))
    if request.method == 'POST':
        db = next(get_db())
        try:
            gerenciador = GerenciadorLeiloes(db)
            novos_dados = {
                'nome': request.form['nome'],
                'cpf': request.form['cpf'],
                'email': request.form['email'],
                'data_nascimento': datetime.strptime(request.form['data_nascimento'], '%Y-%m-%d')
            }
            gerenciador.editar_participante(g.user.id, novos_dados)
            flash("Perfil atualizado com sucesso!", "success")
        except (ValueError, IntegrityError) as e:
            flash(f"Erro ao atualizar o perfil: {e}", "danger")
        finally:
            db.close()
        return redirect(url_for('perfil'))
    return render_template('perfil.html')

@app.route('/dashboard', endpoint='dashboard')
@role_required('admin')
def dashboard():
    return render_template('dashboard.html')

# --- API Endpoints para o Dashboard ---
@app.route('/api/dados/leiloes')
@role_required('admin')
def dados_leiloes():
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        dados = gerenciador.contar_leiloes_por_status()
        return jsonify(dados)
    finally:
        db.close()

@app.route('/api/dados/participantes')
@role_required('admin')
def dados_participantes():
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        dados = gerenciador.contar_participantes_por_dia()
        return jsonify(dados)
    finally:
        db.close()

@app.route('/api/dados/lances')
@role_required('admin')
def dados_lances():
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        dados = gerenciador.contar_lances_por_dia()
        return jsonify(dados)
    finally:
        db.close()

@app.route('/alterar_senha', methods=['POST'], endpoint='alterar_senha')
def alterar_senha():
    if g.user is None:
        return redirect(url_for('login'))
    current_password = request.form['current_password']
    new_password = request.form['new_password']
    confirm_password = request.form['confirm_password']
    if not g.user.check_password(current_password):
        flash("Senha atual incorreta.", "danger")
        return redirect(url_for('perfil'))
    if new_password != confirm_password:
        flash("As novas senhas não conferem.", "danger")
        return redirect(url_for('perfil'))
    db = next(get_db())
    try:
        gerenciador = GerenciadorLeiloes(db)
        gerenciador.editar_participante(g.user.id, {'password': new_password})
        flash("Senha alterada com sucesso!", "success")
    except ValueError as e:
        flash(f"Erro ao alterar a senha: {e}", "danger")
    finally:
        db.close()
    return redirect(url_for('perfil'))

if __name__ == '__main__':
    with app.app_context():
        db = next(get_db())
        gerenciador = GerenciadorLeiloes(db)
        leiloes_ativos = gerenciador.listar_leiloes(estado=EstadoLeilao.INATIVO)['items'] + \
                         gerenciador.listar_leiloes(estado=EstadoLeilao.ABERTO)['items']
        for leilao in leiloes_ativos:
            if leilao.data_fim > datetime.now():
                scheduler.add_job(job_abrir_leilao, 'date', run_date=leilao.data_inicio, args=[leilao.id], id=f'abrir_leilao_{leilao.id}', replace_existing=True)
                scheduler.add_job(job_finalizar_leilao, 'date', run_date=leilao.data_fim, args=[leilao.id], id=f'finalizar_leilao_{leilao.id}', replace_existing=True)
                print(f"Agendando jobs para o leilão {leilao.id}")
scheduler.start()
socketio.run(app, host='0.0.0.0', debug=True, use_reloader=False)
