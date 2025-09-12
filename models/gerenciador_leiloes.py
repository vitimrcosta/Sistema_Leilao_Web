from datetime import datetime
from typing import List
from sqlalchemy.orm import Session
from models.leilao import Leilao, EstadoLeilao
from models.participante import Participante
from models.lance import Lance
from services.email_service import EmailService
import os

from sqlalchemy import func

# Classe responsável por gerenciar todas as operações relacionadas a leilões e participantes.
class GerenciadorLeiloes:
    def __init__(self, db: Session):
        self.db = db

    def contar_leiloes_por_status(self):
        from collections import Counter
        counts = self.db.query(Leilao.estado, func.count(Leilao.id)).group_by(Leilao.estado).all()
        # Convertendo a lista de tuplas para um dicionário de contagem
        return {estado.name: count for estado, count in counts}

    def contar_participantes_por_dia(self, dias=30):
        from datetime import date, timedelta
        data_limite = date.today() - timedelta(days=dias)
        resultado = self.db.query(
            func.date(Participante.data_criacao),
            func.count(Participante.id)
        ).filter(
            Participante.data_criacao >= data_limite
        ).group_by(
            func.date(Participante.data_criacao)
        ).order_by(
            func.date(Participante.data_criacao)
        ).all()
        return {data: contagem for data, contagem in resultado}

    def contar_lances_por_dia(self, dias=30):
        from datetime import date, timedelta
        data_limite = date.today() - timedelta(days=dias)
        resultado = self.db.query(
            func.date(Lance.data_hora),
            func.count(Lance.id)
        ).filter(
            Lance.data_hora >= data_limite
        ).group_by(
            func.date(Lance.data_hora)
        ).order_by(
            func.date(Lance.data_hora)
        ).all()
        return {data: contagem for data, contagem in resultado}

    # Adiciona um novo leilão.
    def adicionar_leilao(self, leilao: Leilao):
        self.db.add(leilao)
        self.db.commit()
        self.db.refresh(leilao)
        return leilao

    def adicionar_participante(self, participante: Participante):
        self.db.add(participante)
        self.db.commit()
        self.db.refresh(participante)
        return participante

    def listar_participantes(self) -> List[Participante]:
        return self.db.query(Participante).all()

    def encontrar_leilao_por_id(self, leilao_id: int) -> Leilao:
        return self.db.query(Leilao).filter(Leilao.id == leilao_id).first()

    def encontrar_participante_por_cpf(self, cpf: str) -> Participante:
        return self.db.query(Participante).filter(Participante.cpf == cpf).first()

    def encontrar_participante_por_id(self, participante_id: int) -> Participante:
        return self.db.query(Participante).filter(Participante.id == participante_id).first()

    def encontrar_participante_por_email(self, email: str) -> Participante:
        return self.db.query(Participante).filter(Participante.email == email).first()

    def abrir_leilao(self, leilao_id: int, data_abertura: datetime):
        leilao = self.encontrar_leilao_por_id(leilao_id)
        if not leilao:
            raise ValueError("Leilão não encontrado")
        leilao.abrir(data_abertura)
        self.db.commit()

    def finalizar_leilao(self, leilao_id: int, data_finalizacao: datetime, imagem_url: str = None):
        leilao = self.encontrar_leilao_por_id(leilao_id)
        if not leilao:
            raise ValueError("Leilão não encontrado")
        
        leilao.finalizar(data_finalizacao)
        self.db.commit()

        # Se o leilão foi finalizado com um vencedor, envia o e-mail.
        if leilao.estado == EstadoLeilao.FINALIZADO:
            try:
                vencedor = leilao.identificar_vencedor().participante
                from flask import url_for
                email_service = EmailService(url_for_func=url_for)
                
                # Obter o caminho absoluto da imagem do leilão
                imagem_path = None
                if leilao.imagem_arquivo:
                    # Assumindo que a pasta 'uploads' está dentro de 'static'
                    # e que o diretório raiz da aplicação é acessível
                    app_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
                    imagem_path = os.path.join(app_root, 'static', 'uploads', leilao.imagem_arquivo)
                    if not os.path.exists(imagem_path):
                        imagem_path = None # Se o arquivo não existir, não o inclua

                email_service.enviar(
                    vencedor.email,
                    f"Parabéns! Você venceu o leilão '{leilao.nome}'",
                    "email_template.html",
                    {
                        "nome_vencedor": vencedor.nome,
                        "nome_item": leilao.nome,
                        "valor_lance": f"{leilao.maior_lance:.2f}",
                        "ano": datetime.now().year,
                        "imagem_url": imagem_url # Manter por enquanto, será substituído por cid
                    },
                    imagem_anexo_path=imagem_path
                )
            except Exception as e:
                # Mesmo que o e-mail falhe, o leilão já foi finalizado.
                # Apenas registra o erro para análise posterior.
                print(f"ALERTA: Leilão ID {leilao.id} finalizado, mas o e-mail para o vencedor falhou: {e}")

    def adicionar_lance(self, leilao_id: int, lance: Lance):
        leilao = self.encontrar_leilao_por_id(leilao_id)
        if not leilao:
            raise ValueError("Leilão não encontrado")
        
        if leilao.estado != EstadoLeilao.ABERTO:
            raise ValueError("Leilão deve estar ABERTO para receber lances")

        if lance.valor < leilao.lance_minimo:
            raise ValueError(f"Lance deve ser >= R${leilao.lance_minimo:.2f}")

        if leilao.lances and lance.valor <= leilao.lances[-1].valor:
            raise ValueError("Lance deve ser maior que o último lance")

        if leilao.lances and lance.participante_id == leilao.lances[-1].participante_id:
            raise ValueError("Participante não pode dar dois lances consecutivos")

        self.db.add(lance)
        self.db.commit()

    def listar_leiloes(self, 
                      estado: EstadoLeilao = None, 
                      data_inicio: datetime = None, 
                      data_fim: datetime = None,
                      page: int = 1,
                      per_page: int = 10) -> List[Leilao]:
        query = self.db.query(Leilao)
        if data_inicio and data_fim and data_inicio > data_fim:
            raise ValueError("Data de início não pode ser maior que data de término")
        if estado:
            query = query.filter(Leilao.estado == estado)
        if data_inicio:
            query = query.filter(Leilao.data_inicio >= data_inicio)
        if data_fim:
            query = query.filter(Leilao.data_fim <= data_fim)
        
        # Apply pagination
        total_items = query.count()
        offset = (page - 1) * per_page
        items = query.offset(offset).limit(per_page).all()
        
        return {
            'items': items,
            'total': total_items,
            'page': page,
            'per_page': per_page,
            'pages': (total_items + per_page - 1) // per_page  # Calculate total pages
        }

    def editar_leilao(self, leilao_id: int, 
                     novo_nome: str = None, 
                     novo_lance_minimo: float = None,
                     nova_data_inicio: datetime = None,
                     nova_data_fim: datetime = None,
                     nova_imagem_arquivo: str = None):
        leilao = self.encontrar_leilao_por_id(leilao_id)
        if not leilao:
            raise ValueError("Leilão não encontrado")

        if novo_nome:
            leilao.nome = novo_nome
        if novo_lance_minimo:
            leilao.lance_minimo = novo_lance_minimo
        if nova_data_inicio:
            leilao.data_inicio = nova_data_inicio
        if nova_data_fim:
            leilao.data_fim = nova_data_fim
        if nova_imagem_arquivo:
            leilao.imagem_arquivo = nova_imagem_arquivo
        
        self.db.commit()
        self.db.refresh(leilao)
        return leilao

    def remover_leilao(self, leilao_id: int):
        leilao = self.encontrar_leilao_por_id(leilao_id)
        if not leilao:
            raise ValueError("Leilão não encontrado")

        if leilao.estado == EstadoLeilao.ABERTO:
            raise ValueError("Não é possível excluir leilões ABERTOS")
        
        if leilao.lances:
            raise ValueError("Não é possível excluir leilões com lances registrados")
        
        self.db.delete(leilao)
        self.db.commit()

    def remover_participante(self, participante: Participante):
        participante_db = self.encontrar_participante_por_cpf(participante.cpf)
        if not participante_db:
            raise ValueError("Participante não encontrado")

        # Verifica se o participante tem lances
        lances = self.db.query(Lance).filter(Lance.participante_id == participante_db.id).count()
        if lances > 0:
            raise ValueError("Participante não pode ser removido (possui lances)")

        self.db.delete(participante_db)
        self.db.commit()

    def remover_participante_por_id(self, participante_id: int):
        participante = self.encontrar_participante_por_id(participante_id)
        if not participante:
            raise ValueError("Participante não encontrado")

        # Verifica se o participante tem lances
        lances = self.db.query(Lance).filter(Lance.participante_id == participante.id).count()
        if lances > 0:
            raise ValueError("Participante não pode ser removido pois possui lances registrados")

        self.db.delete(participante)
        self.db.commit()

    def editar_participante(self, participante_id: int, novos_dados: dict):
        participante = self.encontrar_participante_por_id(participante_id)
        if not participante:
            raise ValueError("Participante não encontrado")

        # Atualiza os campos com os novos dados, se fornecidos
        if 'nome' in novos_dados:
            participante.nome = novos_dados['nome']
        if 'cpf' in novos_dados:
            participante.cpf = participante._validar_cpf(novos_dados['cpf'])
        if 'email' in novos_dados:
            participante.email = participante._validar_email(novos_dados['email'])
        if 'data_nascimento' in novos_dados:
            participante.data_nascimento = novos_dados['data_nascimento']
        if 'password' in novos_dados:
            participante.set_password(novos_dados['password'])
        if 'role' in novos_dados:
            participante.role = novos_dados['role']
        
        self.db.commit()
        self.db.refresh(participante)
        return participante

    def listar_lances_por_participante(self, participante_id: int) -> List[Lance]:
        return self.db.query(Lance).filter(Lance.participante_id == participante_id).all()

    def listar_todos_os_lances(self) -> List[Lance]:
        return self.db.query(Lance).all()

    def remover_lance(self, lance_id: int):
        lance = self.db.query(Lance).filter(Lance.id == lance_id).first()
        if not lance:
            raise ValueError("Lance não encontrado")
        
        self.db.delete(lance)
        self.db.commit()

    def mudar_status_leilao(self, leilao_id: int, novo_status: str):
        leilao = self.encontrar_leilao_por_id(leilao_id)
        if not leilao:
            raise ValueError("Leilão não encontrado")
        
        try:
            novo_estado = EstadoLeilao[novo_status]
            leilao.estado = novo_estado
            self.db.commit()
        except KeyError:
            raise ValueError("Status inválido")