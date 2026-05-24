import subprocess
import os
import shutil

# Caminho absoluto do interpretador do WinPython no hospital
PYTHON_EXE = r"C:\Desk.Old\Bak.2015\Python\WP31230\python-3.12.3.amd64\python.exe"
TARGET_SCRIPT = "AeroBob.py"

def limpar_pastas_antigas():
    print("[LIMPEZA] Removendo caches e builds anteriores...")
    for pasta in ["build", "AeroBob.build", "AeroBob.dist", "AeroBob.onefile-build"]:
        if os.path.exists(pasta):
            try:
                shutil.rmtree(pasta)
                print(f"[OK] Pasta deletada: {pasta}")
            except Exception as e:
                print(f"[AVISO] Não foi possível deletar {pasta}: {e}")

def disparar_compilacao():
    print("\n[NUITKA] Disparando compilação otimizada Onefile...")
    
    comando = [
        PYTHON_EXE, "-m", "nuitka",
        "--onefile",
        "--windows-console-mode=disable",  # Flag atualizada
        "--enable-plugin=tk-inter",        
        # A flag do numpy foi removida pois o Nuitka 4.x já o trata nativamente
        "--include-package=winsdk",
        "--assume-yes-for-downloads",      # O PULO DO GATO: Impede que o Nuitka trave pedindo "Yes/No"
        "--windows-company-name=Ariel",
        "--windows-product-name=AeroBob",
        "--windows-file-version=1.0.0.0",
        "--windows-product-version=1.0.0.0",
        "--lto=yes"
    ]
    
    comando.append(TARGET_SCRIPT)
    
    try:
        processo = subprocess.Popen(comando, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        while True:
            output = processo.stdout.readline()
            if output == '' and processo.poll() is not None:
                break
            if output:
                print(output.strip())
                
        rc = processo.poll()
        if rc == 0:
            print("\n=== [SUCESSO GIGANTE] AeroBob.exe criado com sucesso! ===")
        else:
            print(f"\n[ERRO] O Nuitka retornou código de falha: {rc}")
            
    except Exception as e:
        print(f"[ERRO CRÍTICO] Falha ao executar o processo do Nuitka: {e}")

if __name__ == "__main__":
    if not os.path.exists(TARGET_SCRIPT):
        print(f"[ERRO ABSOLUTO] O arquivo {TARGET_SCRIPT} não foi encontrado nesta pasta!")
    else:
        limpar_pastas_antigas()
        disparar_compilacao()