import getpass
from datetime import datetime
from models.database import get_db, create_db_tables
from models.participante import Participante
from models.gerenciador_leiloes import GerenciadorLeiloes

def main():
    print("--- Criação de Usuário Administrador ---")
    
    # Garante que as tabelas do banco de dados existam
    create_db_tables()
    
    db = next(get_db())
    gerenciador = GerenciadorLeiloes(db)

    try:
        nome = input("Nome completo: ")
        cpf = input("CPF (formato XXX.XXX.XXX-XX): ")
        email = input("Email: ")
        data_nascimento_str = input("Data de Nascimento (formato AAAA-MM-DD): ")
        password = getpass.getpass("Senha: ")
        password_confirm = getpass.getpass("Confirme a Senha: ")

        if password != password_confirm:
            print("\nERRO: As senhas não conferem.")
            return

        data_nascimento = datetime.strptime(data_nascimento_str, '%Y-%m-%d')

        # Cria o participante com o cargo de 'admin'
        admin_user = Participante(
            nome=nome,
            cpf=cpf,
            email=email,
            data_nascimento=data_nascimento,
            password=password,
            role='admin'
        )

        gerenciador.adicionar_participante(admin_user)
        print(f"\nAdministrador '{nome}' criado com sucesso!")

    except ValueError as e:
        print(f"\nERRO de Validação: {e}")
    except Exception as e:
        print(f"\nOcorreu um erro inesperado: {e}")

if __name__ == "__main__":
    main()
