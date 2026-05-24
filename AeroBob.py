import os
import re
import sys
import base64
import threading
import tkinter as tk
import pandas as pd
import cv2
import pytesseract

# ==============================================================================
# CONFIGURAÇÃO E AUTO-DISCOVERY DO TESSERACT
# ==============================================================================
if getattr(sys, 'frozen', False):
    BASE_DIR = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def locate_tesseract():
    direct_path = os.path.join(BASE_DIR, "Tesseract-OCR", "tesseract.exe")
    if os.path.exists(direct_path): return direct_path
    for root, dirs, files in os.walk(BASE_DIR):
        if 'tesseract.exe' in (f.lower() for f in files):
            return os.path.join(root, 'tesseract.exe')
    return None

TESS_PATH = locate_tesseract()
if TESS_PATH:
    pytesseract.pytesseract.tesseract_cmd = TESS_PATH
    print(f"[OK] Tesseract acoplado com sucesso em: {TESS_PATH}")
else:
    print(f"[ERRO FATAL] tesseract.exe não encontrado em {BASE_DIR}")

# ==============================================================================
# 1. MOTOR DE EXTRAÇÃO BLINDADO (VITREA MHT)
# ==============================================================================
def extract_images_securely(doc_path):
    print(f"\n[LENDO] Extraindo imagens de: {os.path.basename(doc_path)}")
    extracted_paths = []
    
    try:
        with open(doc_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()

        jpg_matches = re.findall(r'(/9j/[A-Za-z0-9+/=\s]{2000,})', content)
        png_matches = re.findall(r'(iVBORw0KGgo[A-Za-z0-9+/=\s]{2000,})', content)
        all_matches = [('jpg', m) for m in jpg_matches] + [('png', m) for m in png_matches]

        for i, (ext, b64_raw) in enumerate(all_matches):
            clean_b64 = re.sub(r'\s+', '', b64_raw)
            padding = len(clean_b64) % 4
            if padding: clean_b64 += '=' * (4 - padding)
            
            try:
                img_bytes = base64.b64decode(clean_b64)
                
                if len(img_bytes) < 20480: continue
                if ext == 'jpg' and b'\xff\xd9' not in img_bytes[-50:]: continue
                if ext == 'png' and b'IEND' not in img_bytes[-50:]: continue

                base_doc_name = os.path.basename(doc_path)
                img_name = f"{base_doc_name}-PAGE_{len(extracted_paths)+1:02d}.{ext}"
                img_path = os.path.join(BASE_DIR, img_name)
                
                with open(img_path, 'wb') as out_f:
                    out_f.write(img_bytes)
                    
                extracted_paths.append(img_path)
            except Exception: pass
                
    except Exception as e:
        print(f"[ERRO] Falha ao ler {os.path.basename(doc_path)}: {e}")

    return extracted_paths

# ==============================================================================
# 2. VISÃO COMPUTACIONAL E OCR (TESSERACT)
# ==============================================================================
def parse_image_data(img_path):
    img = cv2.imread(img_path)
    if img is None: return None, False
    h, w, _ = img.shape
    
    # Fatiamento Geométrico Estrito
    top_crop = img[0:int(0.20 * h), 0:w]
    mid_crop = img[int(0.20 * h):int(0.50 * h), 0:w]
    
    # Micro-recortes topográficos (Exclusivos para caçar o ID "Objeto" sem depender da palavra)
    obj_crop_top = img[0:int(0.12 * h), 0:int(0.30 * w)]
    obj_crop_mid = img[int(0.20 * h):int(0.32 * h), 0:int(0.30 * w)]
    
    def clean_for_ocr(crop):
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        _, thresh = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        return pytesseract.image_to_string(thresh, config='--psm 6')
    
    text_top = clean_for_ocr(top_crop)
    text_mid = clean_for_ocr(mid_crop)
    text_obj_top = clean_for_ocr(obj_crop_top)
    text_obj_mid = clean_for_ocr(obj_crop_mid)
    
    print(f"   [OCR] Lendo {os.path.basename(img_path)}...")
    
    def extract_field(regex, text_block):
        match = re.search(regex, text_block, re.IGNORECASE)
        if match: return re.sub(r'\s+', ' ', match.group(1).strip())
        return None

    # Motor Topográfico: Pega a primeira string contendo números que aparecer no micro-recorte
    def extract_id_topografico(text_block):
        for token in text_block.split():
            token = token.strip()
            if len(token) >= 3 and any(char.isdigit() for char in token):
                return token
        return None

    rx_vaso    = r'(LAD|LCX|RCA)'
    rx_faixa   = r'Faixa[^\-\d]*([\-\d]+\s*[aA]\s*[\-\d]+)'
    rx_media   = r'M[ée]dia[^\-\d]*([\-\d\,\.]+)'
    rx_mediana = r'Mediana[^\-\d]*([\-\d\,\.]+)'
    rx_raio    = r'Raio[^\d]*([\d\,\.]+)'
    rx_dp      = r'DP[^\-\d]*([\-\d\,\.]+)'
    rx_vol     = r'Volume[^\d]*([\d\,\.]+)'

    data_top = {
        "Objeto": extract_id_topografico(text_obj_top),
        "Vaso": extract_field(rx_vaso, text_top),
        "Faixa (HU)": extract_field(rx_faixa, text_top),
        "Raio (mm)": extract_field(rx_raio, text_top)
    }
    
    data_mid = {
        "Objeto": extract_id_topografico(text_obj_mid),
        "Vaso": extract_field(rx_vaso, text_mid),
        "Faixa (HU)": extract_field(rx_faixa, text_mid),
        "Média (HU)": extract_field(rx_media, text_mid),
        "Mediana (HU)": extract_field(rx_mediana, text_mid),
        "Raio (mm)": extract_field(rx_raio, text_mid),
        "DP (HU)": extract_field(rx_dp, text_mid),
        "Volume (ml)": extract_field(rx_vol, text_mid)
    }
    
    divergence_found = False

    def get_best(key):
        nonlocal divergence_found
        val1 = data_top.get(key)
        val2 = data_mid.get(key)
        
        if val1 and val2:
            if val1.lower() == val2.lower(): return val1
            else:
                divergence_found = True
                return f"DIVERGE: {val1} vs {val2}"
        return val1 or val2 or "???"
        
    final_data = {
        "Objeto": get_best("Objeto"),
        "Vaso": get_best("Vaso"),
        "Faixa (HU)": get_best("Faixa (HU)"),
        "Média (HU)": get_best("Média (HU)"),
        "Mediana (HU)": get_best("Mediana (HU)"),
        "Raio (mm)": get_best("Raio (mm)"),
        "DP (HU)": get_best("DP (HU)"),
        "Volume (ml)": get_best("Volume (ml)")
    }
    
    dados_validos = [v for v in final_data.values() if v and v != "???"]
    if len(dados_validos) > 0:
        return final_data, divergence_found
    return None, False

# ==============================================================================
# 3. ORQUESTRAÇÃO DE PROCESSOS E FORMATAÇÃO DE EXCEL
# ==============================================================================
def process_documents(ui_app):
    try:
        if not TESS_PATH: raise Exception("Tesseract.exe ausente na pasta raiz.")

        files = [f for f in os.listdir(BASE_DIR) if f.lower().endswith('.doc') and not f.startswith('~')]
        
        if not files:
            ui_app.after(0, lambda: ui_app.show_error("Nenhum arquivo .doc encontrado."))
            return
            
        processed_count = 0
        skipped_count = 0
        total_divergences = 0

        for doc_name in files:
            base_name = os.path.splitext(doc_name)[0]
            excel_path = os.path.join(BASE_DIR, f"{base_name}.xlsx")
            
            if os.path.exists(excel_path): 
                skipped_count += 1
                continue 
                
            doc_path = os.path.join(BASE_DIR, doc_name)
            image_paths = extract_images_securely(doc_path)
            
            if not image_paths: continue
                
            rows = []
            for img_path in image_paths:
                row_data, has_divergence = parse_image_data(img_path)
                if row_data: 
                    rows.append(row_data)
                    if has_divergence: total_divergences += 1
                try: os.remove(img_path)
                except: pass
            
            if rows:
                df = pd.DataFrame(rows, columns=["Objeto", "Vaso", "Faixa (HU)", "Média (HU)", "Mediana (HU)", "Raio (mm)", "DP (HU)", "Volume (ml)"])
                
                # Motor OpenPyXL para Redimensionamento de Colunas (+25%)
                with pd.ExcelWriter(excel_path, engine='openpyxl') as writer:
                    df.to_excel(writer, index=False)
                    worksheet = writer.sheets['Sheet1']
                    worksheet.column_dimensions['C'].width = 16  # Faixa
                    worksheet.column_dimensions['D'].width = 16  # Média
                    worksheet.column_dimensions['E'].width = 16  # Mediana
                    worksheet.column_dimensions['A'].width = 12  # Objeto
                    worksheet.column_dimensions['F'].width = 12  # Raio
                    worksheet.column_dimensions['G'].width = 12  # DP
                    worksheet.column_dimensions['H'].width = 12  # Volume

                processed_count += 1
                
        ui_app.after(0, lambda: ui_app.show_final_status(processed_count, skipped_count, total_divergences))
        
    except Exception as e:
        ui_app.after(0, lambda e=e: ui_app.show_error(e))

# ==============================================================================
# INTERFACE GRÁFICA TKINTER
# ==============================================================================
class AeroBobUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("AeroBob MVP") 
        self.geometry("450x300")
        self.eval('tk::PlaceWindow . center')
        self.configure(bg="#f8f9fa")
        self.resizable(False, False)
        
        self.lbl_icon = tk.Label(self, text="❤️", font=("Segoe UI Emoji", 55), bg="#f8f9fa", fg="#e63946")
        self.lbl_icon.pack(pady=(15, 0))
        
        self.lbl_status = tk.Label(self, text="Extraindo dados...", font=("Segoe UI", 16, "bold"), bg="#f8f9fa", fg="#1d3557")
        self.lbl_status.pack(pady=(0, 5))

        self.lbl_details = tk.Label(self, text="Por favor, aguarde o processamento.", font=("Segoe UI", 11), bg="#f8f9fa", fg="#457b9d", justify=tk.CENTER)
        self.lbl_details.pack(pady=5)
        
        # O frame força o botão a manter um tamanho absoluto imune ao texto interno
        self.btn_frame = tk.Frame(self, bg="#f8f9fa")
        self.btn_frame.pack(side=tk.BOTTOM, pady=20)
        self.btn_ok = tk.Button(self.btn_frame, text="OK", command=self.destroy, font=("Segoe UI", 12, "bold"), 
                                bg="#457b9d", fg="white", width=20, state=tk.DISABLED, relief=tk.FLAT, cursor="hand2")
        self.btn_ok.pack(ipady=4)
        
        threading.Thread(target=process_documents, args=(self,), daemon=True).start()

    def show_final_status(self, processed, skipped, divergences):
        # Cenário 1: Nada processado, apenas pulou (Arquivo já existia)
        if processed == 0 and skipped > 0:
            self.lbl_icon.config(text="✅\n❌", font=("Segoe UI Emoji", 35), fg="#1d3557")
            self.lbl_status.config(text="Processo Concluído", fg="#1d3557")
            self.lbl_details.config(text=f"A tabela NÃO foi criada.\nMotivo: O arquivo .xlsx já existe na pasta ({skipped} pulado).", fg="#e63946")
            self.btn_ok.config(state=tk.NORMAL, bg="#457b9d")
            return

        # Cenário 2: Erro total
        if processed == 0 and skipped == 0:
            self.show_error("Nenhum dado válido extraído.")
            return

        # Cenário 3: Sucesso com ou sem alertas de OCR
        self.lbl_icon.config(text="✅", font=("Segoe UI Emoji", 55), fg="#2a9d8f")
        self.lbl_status.config(text="Processamento Concluído!", fg="#2a9d8f")
        
        detail_text = f"Arquivos extraídos: {processed}\n"
        if skipped > 0: detail_text += f"Arquivos ignorados: {skipped} (.xlsx já existia)\n"
        
        if divergences > 0:
            self.lbl_icon.config(text="⚠️", fg="#f4a261")
            self.lbl_status.config(text="Concluído com Alertas!", fg="#e76f51")
            detail_text += f"\nAtenção: {divergences} linha(s) divergem na leitura Topo vs Meio.\nVerifique as células 'DIVERGE' no Excel."
            self.btn_ok.config(bg="#e76f51")

        self.lbl_details.config(text=detail_text)
        self.btn_ok.config(state=tk.NORMAL)
        
    def show_error(self, err_msg):
        msg = str(err_msg)[:50] + "..." if len(str(err_msg)) > 50 else str(err_msg)
        self.lbl_icon.config(text="💔", font=("Segoe UI Emoji", 55), fg="#d62828")
        self.lbl_status.config(text="Falha Crítica", fg="#d62828")
        self.lbl_details.config(text=f"Erro Técnico:\n{msg}", fg="#d62828")
        self.btn_ok.config(state=tk.NORMAL, bg="#d62828")

if __name__ == "__main__":
    app = AeroBobUI()
    app.mainloop()