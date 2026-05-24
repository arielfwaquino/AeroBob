import subprocess
import os

# Caminho absoluto do interpretador do WinPython no hospital
PYTHON_EXE = r"C:\Desk.Old\Bak.2015\Python\WP31230\python-3.12.3.amd64\python.exe"

def install(package):
    print(f"\n[PIP] Instalando/Atualizando: {package}")
    try:
        subprocess.check_call([PYTHON_EXE, "-m", "pip", "install", package])
        print(f"[OK] {package} processado com sucesso.")
    except Exception as e:
        print(f"[ERRO] Falha ao instalar {package}: {e}")

if __name__ == "__main__":
    print("=== INICIANDO PREPARAÇÃO DO AMBIENTE HOSPITALAR ===")
    subprocess.check_call([PYTHON_EXE, "-m", "pip", "install", "--upgrade", "pip"])
    
    install("winsdk")
    install("opencv-python-headless")
    install("openpyxl")
    install("nuitka")
    install("ordered-set")
    
    # A biblioteca crucial para o modo Onefile funcionar
    install("zstandard") 
    
    print("\n=== AMBIENTE PRONTO PARA COMPILAÇÃO ===")